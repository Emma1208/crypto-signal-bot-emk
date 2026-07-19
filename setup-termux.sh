#!/bin/bash
# Setup automatique sur Termux (Android) pour Crypto Signal Bot EMK
# Copie ce dossier sur le tel, puis :  bash setup-termux.sh
# (ou copie-colle les commandes une par une)

set -e

echo "=== Mise a jour Termux ==="
pkg update -y && pkg upgrade -y

echo "=== Installation Python + git ==="
pkg install -y python git

echo "=== Dependances Python ==="
pip install --upgrade pip
# Le bot utilise urllib (stdlib) -> aucune dependance obligatoire.
# Si tu veux requests plus tard : pip install requests

echo "=== Rendre les scripts executables ==="
chmod +x watchdog.sh run_bot.py

echo "=== IMPORTANT : cree ton .env ==="
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Fichier .env cree. OUVRE-LE et remplis :"
    echo "  TELEGRAM_TOKEN=...   (depuis BotFather)"
    echo "  TELEGRAM_CHAT_ID=... (groupe signaux)"
    echo "  ADMIN_IDS=...        (ton user_id)"
    echo "Edite avec :  nano .env   (ou vim .env)"
fi

echo ""
echo "=== Pour lancer en boucle (watchdog) ==="
echo "  bash watchdog.sh"
echo ""
echo "=== Pour lancer en arriere-plan qui survive a la fermeture de l'app ==="
echo "  termux-wake-lock"
echo "  nohup bash watchdog.sh >/dev/null 2>&1 &"
echo ""
echo "=== Auto-demarrage au boot (installer l'app Termux:Boot) ==="
echo "  cp watchdog.sh ~/.termux/boot/  (apres avoir cree le dossier)"
echo ""
echo "=== Verification ==="
echo "  python3 run_bot.py   # test rapide (Ctrl+C pour arreter)"
