# 🤖 Crypto Signal Bot - Telegram + Mobile Money (RDC)

Bot Telegram qui génère des signaux de trading crypto (analyse technique) et gère les abonnements via Mobile Money RDC (Orange Money, M-Pesa, Airtel Money).

## ✨ Fonctionnalités

- **Signaux techniques automatiques** : EMA, RSI, MACD, Bollinger Bands, Supertrend, ATR
- **Multi-timeframes** : 15m (scalping), 1h (intraday), 4h (swing)
- **Multi-paires** : BTC, ETH, SOL, BNB, XRP (USDT)
- **Abonnements** : Essai 3j gratuit, Mensuel (50k CDF), Annuel (500k CDF)
- **Paiement Mobile Money RDC** : Orange Money, M-Pesa (Vodacom), Airtel Money
- **Base de données SQLite** : Users, subscriptions, signals history, payments
- **Webhook callbacks** : FastAPI pour confirmer les paiements automatiquement

## 📋 Prérequis

- Python 3.10+
- Compte Telegram Bot (@BotFather)
- Compte Exchange (Binance/Bybit/OKX) - clés API **read-only**
- Compte Mobile Money marchand (Orange/M-Pesa/Airtel RDC)
- Serveur avec HTTPS public pour webhooks (ngrok, Cloudflare Tunnel, VPS)

## 🚀 Installation

```bash
# 1. Cloner et installer
cd crypto-signal-bot
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2. Configuration
cp config.yaml config.local.yaml
# Éditer config.local.yaml avec vos secrets

# 3. Lancer le bot
python -m bot

# 4. (Optionnel) Lancer le webhook server sur un autre port/processus
python -m bot.webhook
```

## ⚙️ Configuration (`config.yaml`)

```yaml
telegram:
  bot_token: "123456:ABC-DEF..."           # @BotFather
  admin_chat_id: 123456789                 # Votre user ID Telegram

exchange:
  name: "binance"                          # binance, bybit, okx
  api_key: "read-only-key"
  api_secret: "read-only-secret"
  testnet: false

mobile_money:
  provider: "orange"                       # orange, mpesa, airtel
  merchant_id: "MERCH123"
  api_key: "key"
  api_secret: "secret"
  callback_url: "https://votre-domaine.com/webhook/mobile-money"
  currency: "CDF"
  sandbox: true

database:
  path: "data/bot.db"

signals:
  symbols: ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]
  timeframes: ["15m", "1h", "4h"]
  check_interval_seconds: 300

subscription:
  free_trial_days: 3
  monthly_price_cdf: 50000
  yearly_price_cdf: 500000

logging:
  level: "INFO"
  file: "logs/bot.log"
```

## 📱 Commandes Utilisateur

| Commande | Description |
|----------|-------------|
| `/start` | Menu principal + statut abonnement |
| `/status` | État de l'abonnement actuel |
| `/subscribe` | Voir offres + payer |
| `/mysub` | Détails abonnement |
| `/help` | Guide complet |

## 🛠️ Commandes Admin

| Commande | Description |
|----------|-------------|
| `/admin_stats` | Statistiques globales |
| `/admin_broadcast <msg>` | Message à tous les abonnés actifs |

## 🔄 Flux de paiement

1. User `/subscribe` → choisit plan
2. Bot demande téléphone → initie paiement Mobile Money
3. User paie sur son téléphone (USSD / prompt / lien)
4. Provider appelle `callback_url` (webhook)
5. Webhook vérifie signature → met à jour DB → active abonnement
6. Bot notifie user → signaux débloqués

## 📊 Architecture

```
┌─────────────┐     ┌─────────────┐     ┌──────────────┐
│  Telegram   │────▶│   Bot App   │────▶│  Exchange    │
│   User      │     │  (Polling)  │     │  (ccxt)      │
└─────────────┘     └──────┬──────┘     └──────────────┘
                           │
                    ┌──────▼──────┐     ┌──────────────┐
                    │  Database   │────▶│  Scheduler   │
                    │  (SQLite)   │     │  (APScheduler)│
                    └──────┬──────┘     └──────────────┘
                           │
                    ┌──────▼──────┐
                    │  Mobile $   │
                    │  (Webhook)  │
                    └─────────────┘
```

## ☁️ Déploiement Production

### Option 1: VPS + systemd
```ini
# /etc/systemd/system/crypto-bot.service
[Unit]
Description=Crypto Signal Bot
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/crypto-signal-bot
ExecStart=/home/ubuntu/crypto-signal-bot/venv/bin/python -m bot
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

```ini
# /etc/systemd/system/crypto-webhook.service
[Unit]
Description=Crypto Signal Bot Webhook
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/crypto-signal-bot
ExecStart=/home/ubuntu/crypto-signal-bot/venv/bin/python -m bot.webhook
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

### Option 2: Docker
```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD ["python", "-m", "bot"]
```

```yaml
# docker-compose.yml
version: '3.8'
services:
  bot:
    build: .
    command: python -m bot
    volumes:
      - ./data:/app/data
      - ./logs:/app/logs
    env_file: .env
    restart: unless-stopped

  webhook:
    build: .
    command: python -m bot.webhook
    ports:
      - "8080:8080"
    volumes:
      - ./data:/app/data
      - ./logs:/app/logs
    env_file: .env
    restart: unless-stopped
```

### Option 3: Cloudflare Tunnel (gratuit HTTPS)
```bash
cloudflared tunnel --url http://localhost:8080
# Donne une URL https://xxx.trycloudflare.com
# Mettre dans config.yaml: callback_url
```

## 📁 Structure

```
crypto-signal-bot/
├── config.yaml              # Config template (commité)
├── config.local.yaml        # Vos secrets (gitignored)
├── requirements.txt
├── data/                    # SQLite DB (gitignored)
├── logs/                    # Logs (gitignored)
└── bot/
    ├── __init__.py          # Main entry point
    ├── database.py          # SQLite layer
    ├── exchange.py          # ccxt + indicateurs + signaux
    ├── mobile_money.py      # Orange/M-Pesa/Airtel providers
    ├── scheduler.py         # APScheduler signaux périodiques
    ├── handlers.py          # Commandes Telegram + callbacks
    └── webhook.py           # FastAPI callbacks Mobile Money
```

## ⚠️ Disclaimer

> **Ce bot fournit des signaux basés sur l'analyse technique uniquement.**
> **Ce n'est PAS un conseil financier.** Les performances passées ne garantissent pas les résultats futurs.
> Tradez à vos propres risques. Gérez votre money management (max 1-2% par trade, stop-loss obligatoire).

## 📝 License

MIT - Utilisation libre, modification, distribution.

---

**Développé pour le marché RDC** 🇨🇩 avec ❤️