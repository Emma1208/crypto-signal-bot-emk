"""
Crypto Signal Bot - Main entry point
Telegram bot for crypto trading signals with Mobile Money subscriptions (RDC)
"""
import asyncio
import logging
import signal
import sys
from pathlib import Path

import yaml
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters

from bot.handlers import (
    start_cmd, help_cmd, status_cmd, subscribe_cmd, mysub_cmd,
    signal_callback, payment_callback, admin_stats_cmd, admin_broadcast_cmd
)
from bot.scheduler import SignalScheduler
from bot.database import Database
from bot.exchange import ExchangeClient
from bot.mobile_money import MobileMoneyClient


def load_config() -> dict:
    config_path = Path("config.yaml")
    if not config_path.exists():
        raise FileNotFoundError("config.yaml not found. Copy config.yaml.example and fill in your secrets.")
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def setup_logging(config: dict):
    log_config = config.get("logging", {})
    level = getattr(logging, log_config.get("level", "INFO"))
    log_file = log_config.get("file", "logs/bot.log")
    
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)
    
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout)
        ]
    )
    # Quiet noisy loggers
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.INFO)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)


async def main():
    config = load_config()
    setup_logging(config)
    logger = logging.getLogger(__name__)
    
    logger.info("Starting Crypto Signal Bot...")
    
    # Initialize components
    db = Database(config["database"]["path"])
    await db.init()
    
    exchange = ExchangeClient(config["exchange"])
    mobile_money = MobileMoneyClient(config["mobile_money"])
    scheduler = SignalScheduler(db, exchange, config["signals"])
    
    # Build Telegram application
    app = Application.builder().token(config["telegram"]["bot_token"]).build()
    
    # Store shared objects in bot_data
    app.bot_data["db"] = db
    app.bot_data["exchange"] = exchange
    app.bot_data["mobile_money"] = mobile_money
    app.bot_data["scheduler"] = scheduler
    app.bot_data["config"] = config
    
    # Register handlers
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("subscribe", subscribe_cmd))
    app.add_handler(CommandHandler("mysub", mysub_cmd))
    app.add_handler(CommandHandler("admin_stats", admin_stats_cmd))
    app.add_handler(CommandHandler("admin_broadcast", admin_broadcast_cmd))
    app.add_handler(CallbackQueryHandler(signal_callback, pattern="^signal_"))
    app.add_handler(CallbackQueryHandler(payment_callback, pattern="^pay_"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, lambda u, c: None))  # placeholder
    
    # Start scheduler
    await scheduler.start()
    
    # Graceful shutdown
    stop_event = asyncio.Event()
    
    def _signal_handler():
        logger.info("Shutdown signal received")
        stop_event.set()
    
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _signal_handler)
        except NotImplementedError:
            pass  # Windows
    
    # Run bot
    logger.info("Bot running. Press Ctrl+C to stop.")
    async with app:
        await app.start()
        await app.updater.start_polling(allowed_updates=["message", "callback_query"])
        await stop_event.wait()
        await app.updater.stop()
        await app.stop()
    
    await scheduler.stop()
    await db.close()
    logger.info("Bot stopped cleanly.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logging.exception("Fatal error: %s", e)
        sys.exit(1)