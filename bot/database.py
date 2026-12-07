"""
Database layer - SQLite for users, subscriptions, signals history
"""
import aiosqlite
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any


logger = logging.getLogger(__name__)


class Database:
    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: Optional[aiosqlite.Connection] = None

    async def init(self):
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._create_tables()
        logger.info("Database initialized at %s", self.db_path)

    async def _create_tables(self):
        await self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                language_code TEXT DEFAULT 'fr',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                plan TEXT NOT NULL,              -- 'trial', 'monthly', 'yearly'
                status TEXT NOT NULL DEFAULT 'active',  -- 'active', 'expired', 'cancelled', 'pending'
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP NOT NULL,
                payment_ref TEXT,                -- Mobile Money transaction ref
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            );

            CREATE TABLE IF NOT EXISTS signals_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                signal_type TEXT NOT NULL,       -- 'LONG', 'SHORT', 'NEUTRAL'
                entry_price REAL NOT NULL,
                stop_loss REAL,
                take_profit_1 REAL,
                take_profit_2 REAL,
                take_profit_3 REAL,
                confidence INTEGER,              -- 0-100
                rationale TEXT,                  -- JSON with indicators
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(symbol, timeframe, sent_at)
            );

            CREATE TABLE IF NOT EXISTS signal_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                delivered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                read_at TIMESTAMP,
                FOREIGN KEY (signal_id) REFERENCES signals_history(id),
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            );

            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                provider TEXT NOT NULL,          -- 'orange', 'mpesa', 'airtel'
                amount_cdf INTEGER NOT NULL,
                currency TEXT DEFAULT 'CDF',
                status TEXT NOT NULL DEFAULT 'pending',  -- 'pending', 'completed', 'failed', 'refunded'
                external_ref TEXT,               -- Provider transaction ID
                our_ref TEXT NOT NULL UNIQUE,    -- Our internal reference
                plan TEXT NOT NULL,              -- 'monthly', 'yearly'
                callback_data TEXT,              -- Raw callback from provider
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            );

            CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(user_id);
            CREATE INDEX IF NOT EXISTS idx_subscriptions_status ON subscriptions(status);
            CREATE INDEX IF NOT EXISTS idx_signals_symbol_time ON signals_history(symbol, timeframe);
            CREATE INDEX IF NOT EXISTS idx_payments_user ON payments(user_id);
            CREATE INDEX IF NOT EXISTS idx_payments_ref ON payments(our_ref);
        """)
        await self._conn.commit()

    # --- Users ---
    async def upsert_user(self, user_id: int, username: str = None, first_name: str = None, 
                          last_name: str = None, language_code: str = "fr") -> None:
        await self._conn.execute("""
            INSERT INTO users (user_id, username, first_name, last_name, language_code, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET
                username=excluded.username,
                first_name=excluded.first_name,
                last_name=excluded.last_name,
                language_code=excluded.language_code,
                updated_at=CURRENT_TIMESTAMP
        """, (user_id, username, first_name, last_name, language_code))
        await self._conn.commit()

    async def get_user(self, user_id: int) -> Optional[Dict]:
        cursor = await self._conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

    # --- Subscriptions ---
    async def create_subscription(self, user_id: int, plan: str, days: int, payment_ref: str = None) -> int:
        expires = datetime.utcnow() + timedelta(days=days)
        cursor = await self._conn.execute("""
            INSERT INTO subscriptions (user_id, plan, status, expires_at, payment_ref)
            VALUES (?, ?, 'active', ?, ?)
        """, (user_id, plan, expires, payment_ref))
        await self._conn.commit()
        return cursor.lastrowid

    async def get_active_subscription(self, user_id: int) -> Optional[Dict]:
        cursor = await self._conn.execute("""
            SELECT * FROM subscriptions 
            WHERE user_id = ? AND status = 'active' AND expires_at > CURRENT_TIMESTAMP
            ORDER BY expires_at DESC LIMIT 1
        """, (user_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_subscription_status(self, user_id: int) -> Dict[str, Any]:
        sub = await self.get_active_subscription(user_id)
        if not sub:
            return {"has_subscription": False, "plan": None, "expires_at": None, "days_left": 0}
        expires = datetime.fromisoformat(sub["expires_at"])
        days_left = (expires - datetime.utcnow()).days
        return {
            "has_subscription": True,
            "plan": sub["plan"],
            "expires_at": sub["expires_at"],
            "days_left": max(0, days_left)
        }

    async def expire_old_subscriptions(self) -> int:
        cursor = await self._conn.execute("""
            UPDATE subscriptions SET status = 'expired' 
            WHERE status = 'active' AND expires_at <= CURRENT_TIMESTAMP
        """)
        await self._conn.commit()
        return cursor.rowcount

    # --- Signals ---
    async def save_signal(self, symbol: str, timeframe: str, signal_type: str,
                          entry_price: float, stop_loss: float, tp1: float, tp2: float, tp3: float,
                          confidence: int, rationale: str) -> int:
        cursor = await self._conn.execute("""
            INSERT INTO signals_history 
            (symbol, timeframe, signal_type, entry_price, stop_loss, take_profit_1, take_profit_2, take_profit_3, confidence, rationale)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (symbol, timeframe, signal_type, entry_price, stop_loss, tp1, tp2, tp3, confidence, rationale))
        await self._conn.commit()
        return cursor.lastrowid

    async def get_recent_signals(self, symbol: str = None, timeframe: str = None, limit: int = 50) -> List[Dict]:
        query = "SELECT * FROM signals_history WHERE 1=1"
        params = []
        if symbol:
            query += " AND symbol = ?"
            params.append(symbol)
        if timeframe:
            query += " AND timeframe = ?"
            params.append(timeframe)
        query += " ORDER BY sent_at DESC LIMIT ?"
        params.append(limit)
        cursor = await self._conn.execute(query, params)
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def log_delivery(self, signal_id: int, user_id: int) -> None:
        await self._conn.execute("""
            INSERT OR IGNORE INTO signal_deliveries (signal_id, user_id) VALUES (?, ?)
        """, (signal_id, user_id))
        await self._conn.commit()

    # --- Payments ---
    async def create_payment(self, user_id: int, provider: str, amount_cdf: int, 
                             plan: str, our_ref: str) -> int:
        cursor = await self._conn.execute("""
            INSERT INTO payments (user_id, provider, amount_cdf, plan, our_ref, status)
            VALUES (?, ?, ?, ?, ?, 'pending')
        """, (user_id, provider, amount_cdf, plan, our_ref))
        await self._conn.commit()
        return cursor.lastrowid

    async def update_payment(self, our_ref: str, status: str, external_ref: str = None, 
                             callback_data: str = None) -> bool:
        query = "UPDATE payments SET status = ?, completed_at = CURRENT_TIMESTAMP"
        params = [status]
        if external_ref:
            query += ", external_ref = ?"
            params.append(external_ref)
        if callback_data:
            query += ", callback_data = ?"
            params.append(callback_data)
        query += " WHERE our_ref = ?"
        params.append(our_ref)
        cursor = await self._conn.execute(query, params)
        await self._conn.commit()
        return cursor.rowcount > 0

    async def get_payment(self, our_ref: str) -> Optional[Dict]:
        cursor = await self._conn.execute("SELECT * FROM payments WHERE our_ref = ?", (our_ref,))
        row = await cursor.fetchone()
        return dict(row) if row else None

    # --- Admin / Stats ---
    async def get_stats(self) -> Dict[str, Any]:
        stats = {}
        cursor = await self._conn.execute("SELECT COUNT(*) as c FROM users")
        stats["total_users"] = (await cursor.fetchone())["c"]
        
        cursor = await self._conn.execute("SELECT COUNT(*) as c FROM subscriptions WHERE status='active' AND expires_at > CURRENT_TIMESTAMP")
        stats["active_subscriptions"] = (await cursor.fetchone())["c"]
        
        cursor = await self._conn.execute("SELECT COUNT(*) as c FROM payments WHERE status='completed'")
        stats["completed_payments"] = (await cursor.fetchone())["c"]
        
        cursor = await self._conn.execute("SELECT SUM(amount_cdf) as total FROM payments WHERE status='completed'")
        row = await cursor.fetchone()
        stats["total_revenue_cdf"] = row["total"] or 0
        
        cursor = await self._conn.execute("SELECT COUNT(*) as c FROM signals_history WHERE sent_at > datetime('now', '-24 hours')")
        stats["signals_24h"] = (await cursor.fetchone())["c"]
        
        return stats

    async def get_all_active_users(self) -> List[int]:
        cursor = await self._conn.execute("""
            SELECT DISTINCT s.user_id FROM subscriptions s
            WHERE s.status = 'active' AND s.expires_at > CURRENT_TIMESTAMP
        """)
        rows = await cursor.fetchall()
        return [r["user_id"] for r in rows]

    async def close(self):
        if self._conn:
            await self._conn.close()
            self._conn = None
            logger.info("Database connection closed")