# Crypto Signal Bot EMK

Bot Telegram de signaux crypto automatiques (SOL / DOGE / LTC) avec monétisation
Mobile Money (M-Pesa RDC). Stratégie : RSI(14) + EMA(20/100), Risk/Reward 3:1.

## Composants
- `crypto_signal_bot.py` — moteur de scan Binance (API publique, zéro dépendance) + indicateurs.
- `payments.py` — gestion des abonnés (fichier `subscribers.json`).
- `run_bot.py` — bot maître : écoute commandes Telegram + diffuse les signaux en DM aux abonnés actifs.
- `backtest.py` — backtest historique de la stratégie (données Binance réelles).
- `optimizer.py` — grille d'optimisation des paramètres.
- `get_chat_id.py` — utilitaire de capture du chat_id d'un groupe.

## Installation
```bash
pip install requests   # (si besoin de requests; le bot utilise urllib par defaut)
cp .env.example .env   # puis remplis TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, ADMIN_IDS
```

## Lancer
```bash
python3 run_bot.py
```

## Commandes Telegram
- `/start` — menu + infos abonnement Mobile Money
- `/pay <reference>` — demande d'abonnement après paiement
- `/status` — état de l'abonnement
- Admin : `/approve <user_id>`, `/deny <user_id>`, `/list`, `/broadcast <msg>`

## ⚠️ Avertissement
Ce bot fournit des signaux à titre informatif. **Ce n'est pas un conseil en
investissement.** Le trading comporte des risques de perte. DYOR.
