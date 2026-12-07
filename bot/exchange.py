"""
Exchange client - Fetch OHLCV data and generate technical signals
Supports Binance, Bybit, OKX via ccxt
"""
import ccxt.async_support as ccxt
import logging
import pandas as pd
import numpy as np
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
import json


logger = logging.getLogger(__name__)


@dataclass
class Signal:
    symbol: str
    timeframe: str
    signal_type: str          # "LONG", "SHORT", "NEUTRAL"
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    take_profit_3: float
    confidence: int           # 0-100
    rationale: Dict           # indicators used


class ExchangeClient:
    def __init__(self, config: Dict):
        self.config = config
        self.exchange_name = config.get("name", "binance").lower()
        self.api_key = config.get("api_key", "")
        self.api_secret = config.get("api_secret", "")
        self.testnet = config.get("testnet", False)
        self.exchange: Optional[ccxt.Exchange] = None
        self._init_exchange()

    def _init_exchange(self):
        exchange_class = getattr(ccxt, self.exchange_name)
        self.exchange = exchange_class({
            "apiKey": self.api_key,
            "secret": self.api_secret,
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
        })
        if self.testnet and hasattr(self.exchange, "set_sandbox_mode"):
            self.exchange.set_sandbox_mode(True)
        logger.info("Exchange initialized: %s (testnet=%s)", self.exchange_name, self.testnet)

    async def close(self):
        if self.exchange:
            await self.exchange.close()

    async def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int = 200) -> List[List]:
        """Fetch OHLCV candles: [timestamp, open, high, low, close, volume]"""
        try:
            return await self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
        except Exception as e:
            logger.error("fetch_ohlcv error for %s %s: %s", symbol, timeframe, e)
            return []

    def _to_dataframe(self, ohlcv: List[List]) -> pd.DataFrame:
        df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
        return df

    # --- Technical Indicators ---
    def _ema(self, series: pd.Series, period: int) -> pd.Series:
        return series.ewm(span=period, adjust=False).mean()

    def _rsi(self, series: pd.Series, period: int = 14) -> pd.Series:
        delta = series.diff()
        gain = delta.where(delta > 0, 0).rolling(period).mean()
        loss = -delta.where(delta < 0, 0).rolling(period).mean()
        rs = gain / loss.replace(0, np.nan)
        return 100 - (100 / (1 + rs))

    def _macd(self, series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[pd.Series, pd.Series, pd.Series]:
        ema_fast = self._ema(series, fast)
        ema_slow = self._ema(series, slow)
        macd_line = ema_fast - ema_slow
        signal_line = self._ema(macd_line, signal)
        histogram = macd_line - signal_line
        return macd_line, signal_line, histogram

    def _bollinger_bands(self, series: pd.Series, period: int = 20, std_dev: float = 2) -> Tuple[pd.Series, pd.Series, pd.Series]:
        middle = series.rolling(period).mean()
        std = series.rolling(period).std()
        upper = middle + std_dev * std
        lower = middle - std_dev * std
        return upper, middle, lower

    def _atr(self, df: pd.DataFrame, period: int = 14) -> pd.Series:
        high_low = df["high"] - df["low"]
        high_close = (df["high"] - df["close"].shift()).abs()
        low_close = (df["low"] - df["close"].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        return tr.rolling(period).mean()

    def _supertrend(self, df: pd.DataFrame, period: int = 10, multiplier: float = 3) -> Tuple[pd.Series, pd.Series]:
        """Returns (supertrend_line, trend_direction) where trend_direction: 1=up, -1=down"""
        atr = self._atr(df, period)
        hl2 = (df["high"] + df["low"]) / 2
        upper = hl2 + multiplier * atr
        lower = hl2 - multiplier * atr
        
        supertrend = pd.Series(index=df.index, dtype=float)
        direction = pd.Series(index=df.index, dtype=int)
        
        for i in range(len(df)):
            if i == 0:
                supertrend.iloc[i] = lower.iloc[i]
                direction.iloc[i] = 1
            else:
                if df["close"].iloc[i] > supertrend.iloc[i-1]:
                    supertrend.iloc[i] = max(lower.iloc[i], supertrend.iloc[i-1])
                    direction.iloc[i] = 1
                else:
                    supertrend.iloc[i] = min(upper.iloc[i], supertrend.iloc[i-1])
                    direction.iloc[i] = -1
        return supertrend, direction

    # --- Signal Generation ---
    def analyze(self, symbol: str, timeframe: str, ohlcv: List[List]) -> Optional[Signal]:
        if len(ohlcv) < 50:
            return None
        
        df = self._to_dataframe(ohlcv)
        close = df["close"]
        current_price = close.iloc[-1]
        
        # Indicators
        ema_20 = self._ema(close, 20).iloc[-1]
        ema_50 = self._ema(close, 50).iloc[-1]
        ema_200 = self._ema(close, 200).iloc[-1] if len(close) >= 200 else None
        
        rsi = self._rsi(close).iloc[-1]
        macd_line, signal_line, histogram = self._macd(close)
        macd_val = macd_line.iloc[-1]
        signal_val = signal_line.iloc[-1]
        hist_val = histogram.iloc[-1]
        
        bb_upper, bb_middle, bb_lower = self._bollinger_bands(close)
        bb_upper_val = bb_upper.iloc[-1]
        bb_lower_val = bb_lower.iloc[-1]
        
        st_line, st_dir = self._supertrend(df)
        st_val = st_line.iloc[-1]
        st_direction = st_dir.iloc[-1]
        
        atr_val = self._atr(df).iloc[-1]
        
        # Scoring system
        long_score = 0
        short_score = 0
        reasons = []
        
        # Trend (EMA alignment)
        if current_price > ema_20 > ema_50:
            long_score += 2
            reasons.append("EMA alignment bullish")
        elif current_price < ema_20 < ema_50:
            short_score += 2
            reasons.append("EMA alignment bearish")
        
        # EMA 200 filter
        if ema_200:
            if current_price > ema_200:
                long_score += 1
                reasons.append("Above EMA200")
            else:
                short_score += 1
                reasons.append("Below EMA200")
        
        # RSI
        if rsi < 30:
            long_score += 2
            reasons.append(f"RSI oversold ({rsi:.1f})")
        elif rsi > 70:
            short_score += 2
            reasons.append(f"RSI overbought ({rsi:.1f})")
        elif 40 < rsi < 60:
            reasons.append(f"RSI neutral ({rsi:.1f})")
        
        # MACD
        if macd_val > signal_val and hist_val > 0:
            long_score += 1
            reasons.append("MACD bullish crossover")
        elif macd_val < signal_val and hist_val < 0:
            short_score += 1
            reasons.append("MACD bearish crossover")
        
        # Bollinger Bands
        if current_price <= bb_lower_val:
            long_score += 1
            reasons.append("Price at BB lower band")
        elif current_price >= bb_upper_val:
            short_score += 1
            reasons.append("Price at BB upper band")
        
        # Supertrend
        if st_direction == 1:
            long_score += 2
            reasons.append("Supertrend UP")
        else:
            short_score += 2
            reasons.append("Supertrend DOWN")
        
        # Determine signal
        if long_score > short_score and long_score >= 4:
            signal_type = "LONG"
            confidence = min(95, 50 + long_score * 5)
            entry = current_price
            sl = entry - atr_val * 2
            tp1 = entry + atr_val * 1.5
            tp2 = entry + atr_val * 3
            tp3 = entry + atr_val * 5
        elif short_score > long_score and short_score >= 4:
            signal_type = "SHORT"
            confidence = min(95, 50 + short_score * 5)
            entry = current_price
            sl = entry + atr_val * 2
            tp1 = entry - atr_val * 1.5
            tp2 = entry - atr_val * 3
            tp3 = entry - atr_val * 5
        else:
            signal_type = "NEUTRAL"
            confidence = max(long_score, short_score) * 5
            entry = current_price
            sl = tp1 = tp2 = tp3 = current_price
        
        rationale = {
            "indicators": {
                "ema_20": round(ema_20, 4),
                "ema_50": round(ema_50, 4),
                "ema_200": round(ema_200, 4) if ema_200 else None,
                "rsi": round(rsi, 1),
                "macd": round(macd_val, 4),
                "macd_signal": round(signal_val, 4),
                "macd_hist": round(hist_val, 4),
                "bb_upper": round(bb_upper_val, 4),
                "bb_lower": round(bb_lower_val, 4),
                "supertrend": round(st_val, 4),
                "supertrend_dir": "UP" if st_direction == 1 else "DOWN",
                "atr": round(atr_val, 4),
            },
            "scores": {"long": long_score, "short": short_score},
            "reasons": reasons,
        }
        
        return Signal(
            symbol=symbol,
            timeframe=timeframe,
            signal_type=signal_type,
            entry_price=round(entry, 4),
            stop_loss=round(sl, 4),
            take_profit_1=round(tp1, 4),
            take_profit_2=round(tp2, 4),
            take_profit_3=round(tp3, 4),
            confidence=confidence,
            rationale=rationale,
        )

    async def get_signal(self, symbol: str, timeframe: str) -> Optional[Signal]:
        ohlcv = await self.fetch_ohlcv(symbol, timeframe, limit=200)
        if not ohlcv:
            return None
        return self.analyze(symbol, timeframe, ohlcv)

    async def get_current_price(self, symbol: str) -> Optional[float]:
        try:
            ticker = await self.exchange.fetch_ticker(symbol)
            return ticker["last"]
        except Exception as e:
            logger.error("fetch_ticker error for %s: %s", symbol, e)
            return None