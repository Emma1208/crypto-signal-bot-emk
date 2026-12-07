"""
Webhook Server for Mobile Money Callbacks
Run separately: python -m bot.webhook
Or integrate with main bot using FastAPI lifespan
"""
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, Header
from fastapi.responses import JSONResponse

from bot.database import Database
from bot.mobile_money import MobileMoneyClient, CallbackData
from bot.__init__ import load_config


logger = logging.getLogger(__name__)

# Global instances (initialized at startup)
db: Database = None
mm_client: MobileMoneyClient = None
config: dict = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global db, mm_client, config
    config = load_config()
    db = Database(config["database"]["path"])
    await db.init()
    mm_client = MobileMoneyClient(config["mobile_money"])
    logger.info("Webhook server started")
    yield
    await db.close()
    logger.info("Webhook server stopped")


app = FastAPI(title="Crypto Signal Bot - Webhooks", lifespan=lifespan)


@app.post("/webhook/mobile-money")
async def mobile_money_webhook(
    request: Request,
    x_signature: str = Header(None),
    x_provider: str = Header(None),
):
    """Handle Mobile Money payment callbacks"""
    global db, mm_client
    
    try:
        # Parse request body
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            data = await request.json()
        elif "application/x-www-form-urlencoded" in content_type:
            form = await request.form()
            data = dict(form)
        else:
            body = await request.body()
            data = {"raw": body.decode()}
        
        logger.info("Webhook received: provider=%s, data_keys=%s", x_provider or "unknown", list(data.keys()))
        
        # Verify callback signature
        headers = {"x_signature": x_signature} if x_signature else {}
        if not mm_client.verify_callback(data, headers):
            logger.warning("Webhook signature verification failed")
            raise HTTPException(status_code=400, detail="Invalid signature")
        
        # Parse callback
        callback: CallbackData = mm_client.parse_callback(data, headers)
        
        if not callback.our_ref:
            logger.warning("Callback missing our_ref")
            raise HTTPException(status_code=400, detail="Missing reference")
        
        # Get payment record
        payment = await db.get_payment(callback.our_ref)
        if not payment:
            logger.warning("Payment not found: %s", callback.our_ref)
            raise HTTPException(status_code=404, detail="Payment not found")
        
        if payment["status"] == "completed":
            logger.info("Payment already processed: %s", callback.our_ref)
            return JSONResponse({"status": "already_processed"})
        
        # Update payment status
        await db.update_payment(
            our_ref=callback.our_ref,
            status=callback.status,
            external_ref=callback.provider_ref,
            callback_data=str(data),
        )
        
        # If successful, activate subscription
        if callback.success and callback.status == "completed":
            # Get plan and days from metadata or payment record
            plan = payment["plan"]
            days = 30 if plan == "monthly" else 365 if plan == "yearly" else 3
            
            await db.create_subscription(
                user_id=payment["user_id"],
                plan=plan,
                days=days,
                payment_ref=callback.provider_ref,
            )
            
            # Notify user
            try:
                from telegram import Bot
                bot = Bot(token=config["telegram"]["bot_token"])
                await bot.send_message(
                    chat_id=payment["user_id"],
                    text=(
                        f"✅ <b>Paiement confirmé !</b>\n\n"
                        f"🎉 Votre abonnement <b>{plan}</b> est maintenant actif.\n"
                        f"⏰ Durée: {days} jours\n"
                        f"🔢 Référence: <code>{callback.provider_ref}</code>\n\n"
                        f"Vous recevrez désormais tous les signaux de trading."
                    ),
                    parse_mode="HTML"
                )
            except Exception as e:
                logger.error("Failed to notify user %d: %s", payment["user_id"], e)
        
        logger.info("Payment %s updated: %s", callback.our_ref, callback.status)
        return JSONResponse({"status": "ok"})
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Webhook error: %s", e)
        raise HTTPException(status_code=500, detail="Internal error")


@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "crypto-signal-bot-webhook"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)