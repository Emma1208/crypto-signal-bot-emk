"""
Signal Scheduler - Periodic signal generation and delivery to subscribed users
"""
import asyncio
import logging
from datetime import datetime
from typing import List, Dict, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from bot.database import Database
from bot.exchange import ExchangeClient


logger = logging.getLogger(__name__)


class SignalScheduler:
    def __init__(self, db: Database, exchange: ExchangeClient, signals_config: Dict):
        self.db = db
        self.exchange = exchange
        self.symbols = signals_config.get("symbols", ["BTCUSDT", "ETHUSDT"])
        self.timeframes = signals_config.get("timeframes", ["15m", "1h", "4h"])
        self.check_interval = signals_config.get("check_interval_seconds", 300)
        self.scheduler = AsyncIOScheduler()
        self._running = False
        self._last_signals: Dict[str, Dict] = {}  # symbol_timeframe -> signal dict

    async def start(self):
        if self._running:
            return
        self.scheduler.add_job(
            self._check_and_send_signals,
            IntervalTrigger(seconds=self.check_interval),
            id="signal_check",
            replace_existing=True,
            max_instances=1,
        )
        self.scheduler.start()
        self._running = True
        logger.info("Signal scheduler started (interval: %ss)", self.check_interval)
        # Run once immediately
        await self._check_and_send_signals()

    async def stop(self):
        if not self._running:
            return
        self.scheduler.shutdown(wait=True)
        self._running = False
        logger.info("Signal scheduler stopped")

    async def _check_and_send_signals(self):
        """Check all symbol/timeframe combos for new signals"""
        if not self._running:
            return
        
        logger.debug("Checking signals for %d symbols x %d timeframes", len(self.symbols), len(self.timeframes))
        
        for symbol in self.symbols:
            for tf in self.timeframes:
                try:
                    await self._process_symbol_timeframe(symbol, tf)
                except Exception as e:
                    logger.error("Error processing %s %s: %s", symbol, tf, e)
        
        # Expire old subscriptions
        expired = await self.db.expire_old_subscriptions()
        if expired:
            logger.info("Expired %d old subscriptions", expired)

    async def _process_symbol_timeframe(self, symbol: str, timeframe: str):
        key = f"{symbol}_{timeframe}"
        
        # Get new signal from exchange
        signal = await self.exchange.get_signal(symbol, timeframe)
        if not signal:
            logger.debug("No signal generated for %s %s", symbol, timeframe)
            return
        
        # Check if signal changed significantly
        last = self._last_signals.get(key)
        if last and self._signal_unchanged(last, signal):
            logger.debug("Signal unchanged for %s %s, skipping", symbol, timeframe)
            return
        
        # Save to database
        signal_id = await self.db.save_signal(
            symbol=signal.symbol,
            timeframe=signal.timeframe,
            signal_type=signal.signal_type,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            tp1=signal.take_profit_1,
            tp2=signal.take_profit_2,
            tp3=signal.take_profit_3,
            confidence=signal.confidence,
            rationale=json.dumps(signal.rationale, ensure_ascii=False),
        )
        
        # Update cache
        self._last_signals[key] = {
            "signal_type": signal.signal_type,
            "entry_price": signal.entry_price,
            "confidence": signal.confidence,
        }
        
        # Deliver to active subscribers
        await self._deliver_signal(signal_id, signal)
        
        logger.info("New signal: %s %s -> %s (conf: %d%%)", symbol, timeframe, signal.signal_type, signal.confidence)

    def _signal_unchanged(self, last: Dict, current) -> bool:
        """Check if signal is essentially the same"""
        if last["signal_type"] != current.signal_type:
            return False
        if last["signal_type"] == "NEUTRAL":
            return True
        # For LONG/SHORT, check if entry price moved less than 0.5%
        price_change = abs(last["entry_price"] - current.entry_price) / last["entry_price"]
        return price_change < 0.005

    async def _deliver_signal(self, signal_id: int, signal):
        """Send signal to all active subscribers"""
        from telegram import Bot, InlineKeyboardMarkup, InlineKeyboardButton
        from bot.__init__ import app  # lazy import to avoid circular
        
        # Get bot instance from running application
        # This is a bit hacky - in production, inject bot properly
        try:
            # Get active users
            user_ids = await self.db.get_all_active_users()
            if not user_ids:
                return
            
            bot = app.bot if app else None
            if not bot:
                logger.warning("Bot not available for signal delivery")
                return
            
            # Format message
            msg = self._format_signal_message(signal)
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("📊 Voir détails", callback_data=f"signal_detail_{signal_id}"),
                InlineKeyboardButton("🔔 Désactiver", callback_data="signal_unsub"),
            ]])
            
            sent = 0
            for user_id in user_ids:
                try:
                    await bot.send_message(
                        chat_id=user_id,
                        text=msg,
                        parse_mode="HTML",
                        reply_markup=keyboard,
                        disable_web_page_preview=True
                    )
                    await self.db.log_delivery(signal_id, user_id)
                    sent += 1
                    await asyncio.sleep(0.05)  # Rate limit
                except Exception as e:
                    logger.debug("Failed to send signal to %d: %s", user_id, e)
            
            logger.info("Signal %d delivered to %d/%d users", signal_id, sent, len(user_ids))
            
        except Exception as e:
            logger.error("Signal delivery error: %s", e)

    def _format_signal_message(self, signal) -> str:
        emoji = {"LONG": "🟢", "SHORT": "🔴", "NEUTRAL": "⚪"}.get(signal.signal_type, "⚪")
        tf_emoji = {"15m": "⚡", "1h": "📈", "4h": "📊"}.get(signal.timeframe, "")
        
        lines = [
            f"{emoji} <b>NOUVEAU SIGNAL {signal.signal_type}</b> {tf_emoji}",
            f"📊 <b>{signal.symbol}</b> | ⏰ <b>{signal.timeframe}</b>",
            f"🎯 Confiance: <b>{signal.confidence}%</b>",
            "",
            f"💰 Entrée: <code>{signal.entry_price:,.4f}</code>",
        ]
        
        if signal.signal_type != "NEUTRAL":
            lines.extend([
                f"🛑 Stop Loss: <code>{signal.stop_loss:,.4f}</code>",
                f"✅ TP1: <code>{signal.take_profit_1:,.4f}</code> (1.5x ATR)",
                f"✅ TP2: <code>{signal.take_profit_2:,.4f}</code> (3x ATR)",
                f"✅ TP3: <code>{signal.take_profit_3:,.4f}</code> (5x ATR)",
                "",
                f"📉 Risque/Récompense: ~1:1.5 / 1:3 / 1:5",
            ])
        else:
            lines.append("⏳ Pas de signal clair - Attendre")
        
        lines.extend([
            "",
            f"🕐 {datetime.utcnow().strftime('%H:%M UTC')}",
            f"🤖 Algo: EMA+RSI+MACD+BB+Supertrend",
        ])
        
        return "\n".join(lines)

    # Manual trigger for admin
    async def force_check(self, symbol: str = None, timeframe: str = None):
        if symbol and timeframe:
            await self._process_symbol_timeframe(symbol, timeframe)
        else:
            await self._check_and_send_signals()


import json  # for rationale serialization