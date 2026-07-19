#!/usr/bin/env python3
"""
Backtest du Crypto Signal Bot - PROTOTYPE
=========================================
Rejoue la strategie (RSI + EMA 20/50 + filtre tendance) sur l'historique
BINANCE REEL et mesure la performance :
  - nombre de signaux
  - taux de reussite (TP atteint avant SL)
  - gain/perte cumule (% et en points)
  - meilleure/pires series

Usage : python3 backtest.py
"""

import json
import urllib.request
import urllib.parse
import time

import crypto_signal_bot as bot

BINANCE_KLINES = bot.BINANCE_KLINES

# Parametres de backtest
SYMBOL = "BTCUSDT"
INTERVAL = "15m"          # meme TF que le bot
HISTORY = 3000            # ~ 30j de bougies 15m (96/jour)
MAX_HOLD = 96             # duree max de retention (96 bougies = 1 jour) avant expiration
RR = bot.CONFIG["rr"]     # Risk/Reward : TP = SL x rr
SL_PCT = bot.CONFIG["sl_pct"]


def fetch_history(symbol, interval, limit, retries=3):
    """Recupere 'limit' bougies historiques closes."""
    params = urllib.parse.urlencode({"symbol": symbol, "interval": interval, "limit": limit})
    url = f"{BINANCE_KLINES}?{params}"
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            last = e
            time.sleep(2)
    raise last


def backtest(symbol, interval, history, max_hold):
    raw = fetch_history(symbol, interval, history)
    closes = [float(r[4]) for r in raw]
    highs  = [float(r[2]) for r in raw]
    lows   = [float(r[3]) for r in raw]

    rsi_v = bot.rsi(closes, bot.CONFIG["rsi_period"])
    ef    = bot.ema(closes, bot.CONFIG["ema_fast"])
    es    = bot.ema(closes, bot.CONFIG["ema_slow"])

    trades = []
    # On commence la où les indicateurs sont dispo
    start = bot.CONFIG["ema_slow"]
    for i in range(start, len(closes) - max_hold):
        price = closes[i]
        rsi_n = rsi_v[i]
        ema_f = ef[i]
        ema_s = es[i]
        if rsi_n is None:
            continue

        signal = None
        if rsi_n < bot.CONFIG["rsi_oversold"] and price < ema_s and ema_f >= ema_s:
            signal = "BUY"
        elif rsi_n > bot.CONFIG["rsi_overbought"] and price > ema_s and ema_f <= ema_s:
            signal = "SELL"

        if not signal:
            continue

        entry = price
        if signal == "BUY":
            tp, sl = entry * (1 + SL_PCT * RR), entry * (1 - SL_PCT)
        else:
            tp, sl = entry * (1 - SL_PCT * RR), entry * (1 + SL_PCT)

        # Cherche si TP ou SL est touche en premier dans les max_hold bougies suivantes
        outcome = "EXPIRE"
        exit_price = None
        for j in range(i + 1, min(i + 1 + max_hold, len(closes))):
            h, l = highs[j], lows[j]
            if signal == "BUY":
                if h >= tp:
                    outcome, exit_price = "TP", tp; break
                if l <= sl:
                    outcome, exit_price = "SL", sl; break
            else:
                if l <= tp:
                    outcome, exit_price = "TP", tp; break
                if h >= sl:
                    outcome, exit_price = "SL", sl; break

        if outcome == "EXPIRE":
            exit_price = closes[min(i + max_hold, len(closes) - 1)]
            outcome = "TP" if (exit_price > entry and signal == "BUY") or (exit_price < entry and signal == "SELL") else "SL"

        pnl_pct = (exit_price - entry) / entry * 100 * (1 if signal == "BUY" else -1)
        trades.append({"side": signal, "entry": entry, "exit": exit_price,
                       "outcome": outcome, "pnl_pct": pnl_pct})

    return trades


def report(trades):
    if not trades:
        print("Aucun trade genere sur la periode.")
        return
    n = len(trades)
    wins = [t for t in trades if t["outcome"] == "TP"]
    losses = [t for t in trades if t["outcome"] == "SL"]
    wr = len(wins) / n * 100
    total_pnl = sum(t["pnl_pct"] for t in trades)
    avg_win = sum(t["pnl_pct"] for t in wins) / len(wins) if wins else 0
    avg_loss = sum(t["pnl_pct"] for t in losses) / len(losses) if losses else 0
    best = max(trades, key=lambda t: t["pnl_pct"])
    worst = min(trades, key=lambda t: t["pnl_pct"])

    print("=" * 50)
    print(f"BACKTEST  {SYMBOL}  TF={INTERVAL}  ({n} trades)")
    print("=" * 50)
    print(f"Taux de reussite     : {wr:.1f}%  ({len(wins)} TP / {len(losses)} SL)")
    print(f"Gain cumule (somme)  : {total_pnl:+.2f}%  (sans levier, par trade)")
    print(f"Gain moyen (TP)      : {avg_win:+.2f}%")
    print(f"Perte moyenne (SL)   : {avg_loss:+.2f}%")
    print(f"Ratio gain/perte     : {(abs(avg_win/avg_loss)) if avg_loss else 0:.2f}")
    print(f"Meilleur trade       : {best['side']} +{best['pnl_pct']:.2f}% @ {best['entry']:.0f}")
    print(f"Pire trade           : {worst['side']} {worst['pnl_pct']:+.2f}% @ {worst['entry']:.0f}")
    # Estimation capital si 1% par trade
    cap = 100.0
    for t in trades:
        cap *= (1 + t["pnl_pct"] / 100 * 0.01 * 100)  # 1% du capital par trade
    print("-" * 50)
    print(f"Capital simule (1% risque/trade, 100 -> {cap:.2f})")
    print("=" * 50)

    # Affiche les 10 derniers trades
    print("\nDerniers trades :")
    for t in trades[-10:]:
        print(f"  {t['side']:4} entree {t['entry']:.0f} -> {t['outcome']:2} "
              f"{t['pnl_pct']:+.2f}%")


if __name__ == "__main__":
    print(f"Recuperation de l'historique {SYMBOL} ({HISTORY} bougies {INTERVAL})...")
    t0 = time.time()
    tr = backtest(SYMBOL, INTERVAL, HISTORY, MAX_HOLD)
    print(f"Fait en {time.time()-t0:.1f}s\n")
    report(tr)
