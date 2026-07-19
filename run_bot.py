#!/usr/bin/env python3
"""
Crypto Signal Bot EMK - VERSION MONETISEE (Mobile Money)
=======================================================
- Scanne les signaux (SOL/DOGE/LTC) via crypto_signal_bot.analyze
- Envoie les signaux en DM prive UNIQUEMENT aux abonnes actifs (Mobile Money paye)
- Commandes utilisateur : /start  /pay <ref>  /status
- Commandes admin      : /approve <user_id>  /deny <user_id>  /list  /broadcast <msg>

Config : ADMIN_IDS = tes user_id Telegram (séparés par virgule via env ADMIN_IDS)
Lancement : python3 run_bot.py
"""

import os
import time
import json
import urllib.request
import urllib.parse
import threading

# Charge .env (secret Telegram) - NE PAS commiter .env
def _load_env(path=".env"):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())

_load_env()

import crypto_signal_bot as bot
from payments import SubscriberStore

TOK = os.environ.get("TELEGRAM_TOKEN", "")
ADMIN_IDS = [int(x) for x in os.environ.get("ADMIN_IDS", "8131589581").split(",") if x.strip()]

# Numero Mobile Money affiche (EDITABLE)
MM_INFO = {
    "operator": "M-Pesa",                              # operateur
    "number": "+243818491601",                         # ton numero M-Pesa
    "price_month": "24 000 FC",                        # prix mensuel
    "price_test": "5 000 FC (7 jours)",                # offre decouverte
}
store = SubscriberStore("subscribers.json")

API = f"https://api.telegram.org/bot{TOK}"


def send(chat_id, text, parse=None):
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    req = urllib.request.Request(f"{API}/sendMessage", data=data,
                                 headers={"User-Agent": "Mozilla/5.0"})
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:
        print(f"[send err] {e}")


def broadcast_signal(msg):
    """Envoi du signal a tous les abonnes actifs (DM prive)."""
    actifs = store.list_active()
    if not actifs:
        print("[signal] aucun abonne actif -> signal non diffuse")
        return
    for uid in actifs:
        send(int(uid), "🔔 NOUVEAU SIGNAL\n" + msg)
    print(f"[signal] envoye a {len(actifs)} abonne(s) actif(s)")


def menu_start():
    return (
        "🤖 *CRYPTO SIGNAL BOT EMK*\n"
        "Signaux crypto automatiques (SOL / DOGE / LTC)\n\n"
        "💳 *Abonnement (Mobile Money)*\n"
        f"Opérateurs : {MM_INFO['operator']}\n"
        f"Numéro     : {MM_INFO['number']}\n"
        f"Prix       : {MM_INFO['price_test']}  |  {MM_INFO['price_month']}\n\n"
        "📲 *Pour t'abonner :*\n"
        "1. Paie via Mobile Money vers le numéro ci-dessus\n"
        "2. Envoie :  /pay <ta référence de transaction>\n"
        "3. Admin valide -> tu reçois les signaux en DM\n\n"
        "Commandes : /status  /pay <ref>\n"
        "⚠️ Pas un conseil en investissement. DYOR."
    )


def handle_command(uid, text, name):
    # --- ADMIN ---
    if uid in ADMIN_IDS:
        if text.startswith("/approve"):
            parts = text.split()
            if len(parts) >= 2:
                target = parts[1]
                store.approve(target, days=30, name=name)
                send(uid, f"✅ Abonné {target} approuvé (30j).")
                try:
                    send(int(target), "🎉 Ton abonnement est ACTIF ! Tu recevras les signaux ici en DM.")
                except Exception:
                    pass
            else:
                send(uid, "Usage: /approve <user_id>")
            return
        if text.startswith("/deny"):
            parts = text.split()
            if len(parts) >= 2:
                store.deny(parts[1])
                send(uid, f"❌ Demande {parts[1]} refusée.")
            else:
                send(uid, "Usage: /deny <user_id>")
            return
        if text.startswith("/list"):
            pend = store.list_pending()
            act = store.list_active()
            msg = f"⏳ En attente ({len(pend)}) :\n"
            for k, v in pend.items():
                msg += f"  {k} | ref={v.get('mm_reference')} | {v.get('name','')}\n"
            msg += f"\n✅ Actifs ({len(act)}) :\n"
            for k, v in act.items():
                msg += f"  {k} | jusqu'au {v.get('paid_until')}\n"
            send(uid, msg)
            return
        if text.startswith("/broadcast"):
            msg = text[len("/broadcast "):]
            for u in store.list_active():
                send(int(u), "📢 " + msg)
            send(uid, "Diffusé.")
            return

    # --- UTILISATEUR ---
    if text.startswith("/start"):
        send(uid, menu_start())
    elif text.startswith("/status"):
        st = store.get_status(uid)
        if st.get("status") == "active":
            send(uid, f"✅ Abonné ACTIF jusqu'au {st.get('paid_until')} ({st.get('plan')}).")
        elif st.get("status") == "pending":
            send(uid, f"⏳ Demande en attente (ref={st.get('mm_reference')}). Admin va valider.")
        else:
            send(uid, "❌ Non abonné. Paie via Mobile Money puis /pay <ref>.")
    elif text.startswith("/pay"):
        parts = text.split(" ", 1)
        if len(parts) < 2 or not parts[1].strip():
            send(uid, "Usage: /pay <référence transaction Mobile Money>")
        else:
            ref = parts[1].strip()
            store.add_pending(uid, ref, name)
            send(uid, f"✅ Demande reçue (ref={ref}). En attente de validation par l'admin.")
            for a in ADMIN_IDS:
                send(a, f"🔔 Nouvelle demande abonnement :\nuser_id={uid}\nref={ref}\nname={name}\n-> /approve {uid}")
    else:
        send(uid, "Commande inconnue. /start pour le menu.")


def poll_loop():
    """Ecoute les messages entrants (getUpdates)."""
    offset = 0
    print("[bot] ecoute des commandes...")
    while True:
        try:
            data = urllib.parse.urlencode({"offset": offset, "timeout": 15}).encode()
            req = urllib.request.Request(f"{API}/getUpdates", data=data,
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                upd = json.loads(r.read().decode())
            for u in upd.get("result", []):
                offset = u["update_id"] + 1
                msg = u.get("message")
                if not msg:
                    continue
                uid = msg["from"]["id"]
                name = msg["from"].get("first_name", "")
                txt = msg.get("text", "")
                if txt.startswith("/"):
                    handle_command(uid, txt, name)
        except Exception as e:
            print(f"[poll err] {e}")
            time.sleep(3)
        time.sleep(1)


def scan_loop():
    """Scanne les marches et diffuse aux abonnes actifs."""
    print("[bot] boucle de scan demarree")
    while True:
        try:
            for sym in bot.CONFIG["symbols"]:
                sig = bot.analyze(sym, bot.CONFIG)
                if sig:
                    msg = bot.format_signal(sig)
                    broadcast_signal(msg)
                else:
                    print(f"[scan] {sym}: aucun signal")
        except Exception as e:
            print(f"[scan err] {e}")
        print(f"... attente {bot.CONFIG['loop_seconds']}s\n")
        time.sleep(bot.CONFIG["loop_seconds"])


if __name__ == "__main__":
    # Supprime webhook (sinon getUpdates ne marche pas)
    try:
        urllib.request.urlopen(f"{API}/deleteWebhook?drop_pending_updates=true", timeout=10)
    except Exception:
        pass
    t1 = threading.Thread(target=poll_loop, daemon=True)
    t2 = threading.Thread(target=scan_loop, daemon=True)
    t1.start()
    t2.start()
    t1.join()
