#!/bin/bash
# Watchdog Crypto Signal Bot EMK - Garde le bot en vie sur Termux (Android)
# Relance le bot s'il plante + empeche le telephone de dormir.
# Usage : bash watchdog.sh   (ou via Termux:Boot pour auto-demarrage)

# Empeche le telephone de tuer le processus (commande Termux native)
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock

# Se place dans le dossier du script
cd "$(dirname "$0")"

LOG="bot-watchdog.log"
echo "$(date) - Watchdog demarre (PID $$)" | tee -a "$LOG"

while true; do
    echo "$(date) - Demarrage du bot..." | tee -a "$LOG"
    python3 run_bot.py >> "$LOG" 2>&1
    CODE=$?
    echo "$(date) - Bot arrete (code $CODE). Redemarrage dans 5s..." | tee -a "$LOG"
    # Petite pause avant relance pour eviter une boucle trop agressive
    sleep 5
done
