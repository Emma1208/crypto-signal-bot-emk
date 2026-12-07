"""
Telegram Bot Handlers - Commands and callbacks
"""
import logging
from datetime import datetime
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes, ConversationHandler

from bot.database import Database
from bot.mobile_money import MobileMoneyClient, PaymentRequest


logger = logging.getLogger(__name__)

# Conversation states
WAITING_PHONE = 1


def _get_db(context: ContextTypes.DEFAULT_TYPE) -> Database:
    return context.bot_data["db"]


def _get_mobile_money(context: ContextTypes.DEFAULT_TYPE) -> MobileMoneyClient:
    return context.bot_data["mobile_money"]


def _get_config(context: ContextTypes.DEFAULT_TYPE) -> dict:
    return context.bot_data["config"]


def _is_admin(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    return user_id == context.bot_data["config"]["telegram"]["admin_chat_id"]


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db = _get_db(context)
    
    await db.upsert_user(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        language_code=user.language_code or "fr"
    )
    
    sub_status = await db.get_subscription_status(user.id)
    
    if sub_status["has_subscription"]:
        status_text = (
            f"✅ <b>Abonnement actif</b>: {sub_status['plan']}\n"
            f"⏰ Expire dans: <b>{sub_status['days_left']} jours</b>"
        )
    else:
        status_text = "❌ <b>Pas d'abonnement actif</b>\nUtilisez /subscribe pour voir les offres."
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Voir signaux récents", callback_data="signal_recent")],
        [InlineKeyboardButton("💳 S'abonner", callback_data="sub_menu")],
        [InlineKeyboardButton("ℹ️ Aide", callback_data="help_menu")],
    ])
    
    welcome = (
        f"👋 Bienvenue <b>{user.first_name}</b> !\n\n"
        f"🤖 <b>Crypto Signal Bot</b> - Signaux de trading crypto (BTC, ETH, SOL...)\n"
        f"📈 Analyse technique: EMA, RSI, MACD, Bollinger Bands, Supertrend\n"
        f"💰 Paiement: Mobile Money RDC (Orange, M-Pesa, Airtel)\n\n"
        f"{status_text}\n\n"
        f"Commandes:\n"
        f"/status - État de votre abonnement\n"
        f"/subscribe - Voir les offres\n"
        f"/mysub - Mon abonnement détaillé\n"
        f"/help - Aide complète"
    )
    
    await update.message.reply_html(welcome, reply_markup=keyboard)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = (
        "📖 <b>Guide Crypto Signal Bot</b>\n\n"
        "<b>🎯 Signaux</b>\n"
        "• Générés automatiquement toutes les 5 min\n"
        "• Timeframes: 15m (scalping), 1h (intraday), 4h (swing)\n"
        "• Paires: BTC, ETH, SOL, BNB, XRP (USDT)\n"
        "• Indicateurs: EMA 20/50/200, RSI 14, MACD, BB, Supertrend, ATR\n\n"
        "<b>📊 Types de signaux</b>\n"
        "🟢 <b>LONG</b> - Acheter, cible haussière\n"
        "🔴 <b>SHORT</b> - Vendre, cible baissière\n"
        "⚪ <b>NEUTRAL</b> - Pas de signal clair\n\n"
        "<b>💳 Abonnements</b>\n"
        "• Essai gratuit: 3 jours\n"
        "• Mensuel: 50,000 CDF\n"
        "• Annuel: 500,000 CDF (2 mois offerts)\n"
        "• Paiement: Orange Money / M-Pesa / Airtel Money\n\n"
        "<b>⚠️ Disclaimer</b>\n"
        "Les signaux sont basés sur l'analyse technique uniquement.\n"
        "<b>Ce n'est pas un conseil financier.</b> Tradez à vos risques.\n"
        "Gérez votre risk management (max 1-2% par trade).\n\n"
        "<b>Commandes</b>\n"
        "/start - Menu principal\n"
        "/status - Mon abonnement\n"
        "/subscribe - S'abonner\n"
        "/mysub - Détails abonnement\n"
        "/help - Ce message"
    )
    await update.message.reply_html(help_text)


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db = _get_db(context)
    sub = await db.get_subscription_status(user.id)
    
    if sub["has_subscription"]:
        text = (
            f"📋 <b>Votre abonnement</b>\n\n"
            f"✅ <b>Actif</b>: {sub['plan'].capitalize()}\n"
            f"⏰ Expire le: <code>{sub['expires_at'][:16].replace('T', ' ')} UTC</code>\n"
            f"📅 Jours restants: <b>{sub['days_left']}</b>\n\n"
            f"Utilisez /mysub pour plus de détails."
        )
    else:
        text = (
            f"📋 <b>Votre abonnement</b>\n\n"
            f"❌ <b>Aucun abonnement actif</b>\n\n"
            f"🎁 <b>Essai gratuit</b>: 3 jours disponibles\n"
            f"💳 Utilisez /subscribe pour souscrire."
        )
    
    await update.message.reply_html(text)


async def mysub_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db = _get_db(context)
    sub = await db.get_subscription_status(user.id)
    
    if not sub["has_subscription"]:
        await update.message.reply_html("❌ Aucun abonnement actif. /subscribe pour en prendre un.")
        return
    
    # Get payment history
    # (simplified - would need a method in Database)
    text = (
        f"📋 <b>Détails abonnement</b>\n\n"
        f"🆔 Plan: <b>{sub['plan']}</b>\n"
        f"📅 Début: <code>{sub['expires_at'][:16].replace('T', ' ')} UTC</code> (calculé)\n"
        f"⏰ Expire: <code>{sub['expires_at'][:16].replace('T', ' ')} UTC</code>\n"
        f"📆 Jours restants: <b>{sub['days_left']}</b>\n"
        f"🔄 Renouvellement: {'Auto' if sub['plan'] != 'trial' else 'Manuel'}\n\n"
        f"💡 <b>Astuce</b>: Passez à l'annuel pour économiser 2 mois !"
    )
    await update.message.reply_html(text)


async def subscribe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db = _get_db(context)
    config = _get_config(context)
    mm = _get_mobile_money(context)
    
    sub = await db.get_subscription_status(user.id)
    if sub["has_subscription"]:
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("🔄 Renouveler maintenant", callback_data="sub_renew"),
            InlineKeyboardButton("⬆️ Upgrade annuel", callback_data="sub_upgrade_yearly"),
        ]])
        await update.message.reply_html(
            f"✅ Vous avez déjà un abonnement <b>{sub['plan']}</b> ({sub['days_left']} jours restants).",
            reply_markup=keyboard
        )
        return
    
    trial_text = "🎁 <b>Essai gratuit 3 jours</b> - Sans engagement" if not await _has_used_trial(db, user.id) else ""
    
    monthly_price = config["subscription"]["monthly_price_cdf"]
    yearly_price = config["subscription"]["yearly_price_cdf"]
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🎁 Essai gratuit 3j", callback_data="sub_trial")] if trial_text else [],
        [InlineKeyboardButton(f"📅 Mensuel - {monthly_price:,} CDF", callback_data="sub_monthly")],
        [InlineKeyboardButton(f"📆 Annuel - {yearly_price:,} CDF (économie 2 mois)", callback_data="sub_yearly")],
        [InlineKeyboardButton("❌ Annuler", callback_data="sub_cancel")],
    ])
    
    text = (
        f"💳 <b>Choisissez votre formule</b>\n\n"
        f"🎯 Accès à tous les signaux (5 paires, 3 timeframes)\n"
        f"📱 Notifications temps réel sur Telegram\n"
        f"📊 Historique complet des signaux\n"
        f"🛡️ Support prioritaire\n\n"
        f"{trial_text}\n"
        f"💰 Paiement sécurisé via <b>{mm.provider_name.title()} Money</b> RDC"
    )
    
    await update.message.reply_html(text, reply_markup=keyboard)


async def _has_used_trial(db: Database, user_id: int) -> bool:
    cursor = await db._conn.execute("""
        SELECT 1 FROM subscriptions WHERE user_id = ? AND plan = 'trial' LIMIT 1
    """, (user_id,))
    return await cursor.fetchone() is not None


# --- Callback Handlers ---

async def signal_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    
    if data == "signal_recent":
        db = _get_db(context)
        signals = await db.get_recent_signals(limit=10)
        if not signals:
            await query.edit_message_text("📭 Aucun signal récent.")
            return
        
        lines = ["📊 <b>10 derniers signaux</b>\n"]
        for s in signals:
            emoji = {"LONG": "🟢", "SHORT": "🔴", "NEUTRAL": "⚪"}.get(s["signal_type"], "⚪")
            lines.append(
                f"{emoji} <b>{s['symbol']}</b> {s['timeframe']} → {s['signal_type']} "
                f"@{s['entry_price']:.4f} (conf: {s['confidence']}%)"
            )
        
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("🔄 Actualiser", callback_data="signal_recent"),
            InlineKeyboardButton("🏠 Menu", callback_data="main_menu"),
        ]])
        await query.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup=keyboard)
    
    elif data == "main_menu":
        await start_cmd(update, context)
    
    elif data == "help_menu":
        await help_cmd(update, context)


async def payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user = update.effective_user
    db = _get_db(context)
    mm = _get_mobile_money(context)
    config = _get_config(context)
    
    if data == "sub_menu":
        await subscribe_cmd(update, context)
        return
    
    if data == "sub_cancel":
        await query.edit_message_text("❌ Annulé. /subscribe pour réessayer.")
        return
    
    # Handle subscription selection
    plan_map = {
        "sub_trial": ("trial", 3, 0),
        "sub_monthly": ("monthly", 30, config["subscription"]["monthly_price_cdf"]),
        "sub_yearly": ("yearly", 365, config["subscription"]["yearly_price_cdf"]),
        "sub_renew": ("monthly", 30, config["subscription"]["monthly_price_cdf"]),
        "sub_upgrade_yearly": ("yearly", 365, config["subscription"]["yearly_price_cdf"]),
    }
    
    if data not in plan_map:
        return
    
    plan, days, amount = plan_map[data]
    
    if amount == 0:
        # Free trial
        await db.create_subscription(user.id, plan, days)
        await query.edit_message_text(
            f"🎁 <b>Essai gratuit activé !</b>\n\n"
            f"✅ 3 jours d'accès complet aux signaux\n"
            f"⏰ Expire dans 3 jours\n\n"
            f"Profitez-en pour tester la qualité des signaux !",
            parse_mode="HTML"
        )
        return
    
    # Paid plan - ask for phone number
    context.user_data["pending_sub"] = {"plan": plan, "days": days, "amount": amount}
    
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("❌ Annuler", callback_data="sub_cancel"),
    ]])
    
    await query.edit_message_text(
        f"📱 <b>Paiement {mm.provider_name.title()} Money</b>\n\n"
        f"💰 Montant: <b>{amount:,} CDF</b>\n"
        f"📦 Plan: <b>{plan}</b> ({days} jours)\n\n"
        f"Entrez votre numéro de téléphone (format: +243XXXXXXXXX ou 0XXXXXXXXX):",
        parse_mode="HTML",
        reply_markup=keyboard
    )
    
    return WAITING_PHONE


async def handle_phone_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle phone number input for payment"""
    user = update.effective_user
    phone = update.message.text.strip()
    
    # Validate phone format (DRC)
    phone = phone.replace(" ", "").replace("-", "")
    if phone.startswith("0"):
        phone = "+243" + phone[1:]
    elif phone.startswith("243"):
        phone = "+" + phone
    elif not phone.startswith("+243"):
        await update.message.reply_html("❌ Format invalide. Ex: <code>+24381XXXXXXX</code> ou <code>081XXXXXXX</code>")
        return WAITING_PHONE
    
    pending = context.user_data.get("pending_sub")
    if not pending:
        await update.message.reply_html("❌ Session expirée. /subscribe pour recommencer.")
        return ConversationHandler.END
    
    db = _get_db(context)
    mm = _get_mobile_money(context)
    config = _get_config(context)
    
    # Create payment reference
    our_ref = mm.generate_reference("SUB")
    
    # Save pending payment
    await db.create_payment(
        user_id=user.id,
        provider=mm.provider_name,
        amount_cdf=pending["amount"],
        plan=pending["plan"],
        our_ref=our_ref,
    )
    
    # Initiate payment
    request = PaymentRequest(
        amount_cdf=pending["amount"],
        phone_number=phone,
        reference=our_ref,
        description=f"Abonnement {pending['plan']} - Crypto Signals",
        callback_url=config["mobile_money"]["callback_url"],
        metadata={"user_id": user.id, "plan": pending["plan"], "days": pending["days"]},
    )
    
    await update.message.reply_html("⏳ <b>Traitement du paiement...</b>")
    
    response = await mm.initiate_payment(request)
    
    if response.success:
        msg = (
            f"✅ <b>Paiement initié !</b>\n\n"
            f"📱 Vérifiez votre téléphone <code>{phone}</code>\n"
            f"💰 Montant: <b>{pending['amount']:,} CDF</b>\n"
            f"🔢 Référence: <code>{our_ref}</code>\n\n"
        )
        if response.payment_url:
            msg += f"🔗 <a href='{response.payment_url}'>Payer en ligne</a>\n"
        if response.ussd_code:
            msg += f"📞 Ou composez: <code>{response.ussd_code}</code>\n"
        msg += f"\n⏳ L'abonnement s'activera automatiquement après confirmation."
        
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ J'ai payé", callback_data=f"pay_check_{our_ref}"),
            InlineKeyboardButton("❌ Annuler", callback_data="sub_cancel"),
        ]])
        await update.message.reply_html(msg, reply_markup=keyboard, disable_web_page_preview=True)
    else:
        await update.message.reply_html(
            f"❌ <b>Erreur de paiement</b>\n\n"
            f"Raison: {response.message}\n\n"
            f"Réessayez avec /subscribe ou contactez le support."
        )
    
    context.user_data.pop("pending_sub", None)
    return ConversationHandler.END


async def admin_stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_admin(update.effective_user.id, context):
        await update.message.reply_html("⛔ Commande admin uniquement.")
        return
    
    db = _get_db(context)
    stats = await db.get_stats()
    
    text = (
        f"📊 <b>Stats Admin</b>\n\n"
        f"👥 Utilisateurs totaux: <b>{stats['total_users']}</b>\n"
        f"✅ Abonnements actifs: <b>{stats['active_subscriptions']}</b>\n"
        f"💰 Paiements validés: <b>{stats['completed_payments']}</b>\n"
        f"💵 Revenu total: <b>{stats['total_revenue_cdf']:,} CDF</b>\n"
        f"📈 Signaux (24h): <b>{stats['signals_24h']}</b>"
    )
    await update.message.reply_html(text)


async def admin_broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_admin(update.effective_user.id, context):
        return
    
    if not context.args:
        await update.message.reply_html("Usage: /admin_broadcast <message>")
        return
    
    message = " ".join(context.args)
    db = _get_db(context)
    user_ids = await db.get_all_active_users()
    
    sent = 0
    for uid in user_ids:
        try:
            await context.bot.send_message(uid, f"📢 <b>Annonce</b>\n\n{message}", parse_mode="HTML")
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass
    
    await update.message.reply_html(f"✅ Broadcast envoyé à {sent}/{len(user_ids)} utilisateurs.")


import asyncio  # for broadcast sleep