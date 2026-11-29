import json
import time
import aiosqlite
from typing import Any, Dict, List, Optional
from bot.config import DB_PATH


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                energy INTEGER DEFAULT 80,
                mood TEXT DEFAULT 'chill',
                is_sleeping INTEGER DEFAULT 0,
                wake_attempts INTEGER DEFAULT 0,
                lock_in_mode INTEGER DEFAULT 0,
                pending_ca TEXT,
                pending_chain_hint TEXT,
                last_active REAL DEFAULT 0
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at REAL NOT NULL
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS investigations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                contract_address TEXT NOT NULL,
                chain TEXT,
                symbol TEXT,
                name TEXT,
                price_usd REAL,
                liquidity_usd REAL,
                market_cap REAL,
                volume_24h REAL,
                report_json TEXT,
                created_at TEXT NOT NULL
            )
        ''')
        await db.commit()


async def get_or_create_user(user_id: int) -> Dict[str, Any]:
    now = time.time()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
        if row:
            return dict(row)

        await db.execute(
            "INSERT INTO users (user_id, energy, mood, is_sleeping, wake_attempts, lock_in_mode, last_active) "
            "VALUES (?, 80, 'chill', 0, 0, 0, ?)",
            (user_id, now),
        )
        await db.commit()
        return {
            "user_id": user_id,
            "energy": 80,
            "mood": "chill",
            "is_sleeping": 0,
            "wake_attempts": 0,
            "lock_in_mode": 0,
            "pending_ca": None,
            "pending_chain_hint": None,
            "last_active": now,
        }


async def update_user(user_id: int, **kwargs: Any) -> None:
    if not kwargs:
        return
    cols = ", ".join(f"{k} = ?" for k in kwargs.keys())
    vals = list(kwargs.values()) + [user_id]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE users SET {cols} WHERE user_id = ?", vals)
        await db.commit()


async def add_message(user_id: int, role: str, content: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO conversations (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (user_id, role, content, time.time()),
        )
        await db.commit()


async def get_recent_messages(user_id: int, limit: int = 12) -> List[Dict[str, str]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT role, content FROM conversations WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ) as cur:
            rows = await cur.fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


async def save_investigation(user_id: int, report: Dict[str, Any]) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            '''
            INSERT INTO investigations (
                user_id, contract_address, chain, symbol, name,
                price_usd, liquidity_usd, market_cap, volume_24h, report_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                user_id,
                report.get("address"),
                report.get("chain"),
                report.get("symbol"),
                report.get("name"),
                report.get("price_usd"),
                report.get("liquidity_usd"),
                report.get("market_cap"),
                report.get("volume_24h"),
                json.dumps(report),
                timestamp,
            ),
        )
        await db.commit()


async def get_last_investigation(user_id: int, contract_address: Optional[str] = None) -> Optional[Dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if contract_address:
            sql = (
                "SELECT * FROM investigations WHERE user_id = ? AND LOWER(contract_address) = LOWER(?) "
                "ORDER BY id DESC LIMIT 1"
            )
            params = (user_id, contract_address)
        else:
            sql = "SELECT * FROM investigations WHERE user_id = ? ORDER BY id DESC LIMIT 1"
            params = (user_id,)
        async with db.execute(sql, params) as cur:
            row = await cur.fetchone()
    if not row:
        return None
    result = dict(row)
    if result.get("report_json"):
        try:
            result["report"] = json.loads(result["report_json"])
        except Exception:
            result["report"] = None
    return result


async def get_investigation_history(user_id: int, limit: int = 5) -> List[Dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT contract_address, chain, symbol, name, price_usd, created_at "
            "FROM investigations WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]
