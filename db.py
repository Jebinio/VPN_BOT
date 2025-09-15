import aiosqlite
from typing import Optional, List, Dict, Any

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
	id INTEGER PRIMARY KEY,
	telegram_id INTEGER UNIQUE NOT NULL,
	username TEXT,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS orders (
	id INTEGER PRIMARY KEY,
	telegram_id INTEGER NOT NULL,
	server_location TEXT NOT NULL,
	subscription_months INTEGER NOT NULL,
	price_rub INTEGER NOT NULL,
	status TEXT NOT NULL, -- pending, approved, rejected, provisioned
	payment_screenshot_file_id TEXT,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TRIGGER IF NOT EXISTS trg_orders_updated_at
AFTER UPDATE ON orders
FOR EACH ROW
BEGIN
	UPDATE orders SET updated_at = CURRENT_TIMESTAMP WHERE id = OLD.id;
END;

CREATE TABLE IF NOT EXISTS subscriptions (
	id INTEGER PRIMARY KEY,
	telegram_id INTEGER NOT NULL,
	order_id INTEGER NOT NULL,
	server_location TEXT NOT NULL,
	months INTEGER NOT NULL,
	remna_user_id TEXT,
	connection_key TEXT,
	expires_at DATETIME,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
	FOREIGN KEY(order_id) REFERENCES orders(id)
);
"""


class Database:
	def __init__(self, path: str):
		self._path = path

	async def init(self) -> None:
		async with aiosqlite.connect(self._path) as db:
			await db.executescript(SCHEMA_SQL)
			await db.commit()

	async def upsert_user(self, telegram_id: int, username: Optional[str]) -> None:
		async with aiosqlite.connect(self._path) as db:
			await db.execute(
				"INSERT INTO users (telegram_id, username) VALUES (?, ?) "
				"ON CONFLICT(telegram_id) DO UPDATE SET username=excluded.username",
				(telegram_id, username),
			)
			await db.commit()

	async def create_order(self, telegram_id: int, server_location: str, months: int, price_rub: int) -> int:
		async with aiosqlite.connect(self._path) as db:
			cursor = await db.execute(
				"INSERT INTO orders (telegram_id, server_location, subscription_months, price_rub, status) "
				"VALUES (?, ?, ?, ?, 'pending')",
				(telegram_id, server_location, months, price_rub),
			)
			await db.commit()
			return cursor.lastrowid

	async def set_order_screenshot(self, order_id: int, file_id: str) -> None:
		async with aiosqlite.connect(self._path) as db:
			await db.execute(
				"UPDATE orders SET payment_screenshot_file_id=? WHERE id=?",
				(file_id, order_id),
			)
			await db.commit()

	async def update_order_status(self, order_id: int, status: str) -> None:
		async with aiosqlite.connect(self._path) as db:
			await db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
			await db.commit()

	async def get_order(self, order_id: int) -> Optional[Dict[str, Any]]:
		async with aiosqlite.connect(self._path) as db:
			db.row_factory = aiosqlite.Row
			cursor = await db.execute("SELECT * FROM orders WHERE id=?", (order_id,))
			row = await cursor.fetchone()
			return dict(row) if row else None

	async def list_pending_orders(self) -> List[Dict[str, Any]]:
		async with aiosqlite.connect(self._path) as db:
			db.row_factory = aiosqlite.Row
			cursor = await db.execute("SELECT * FROM orders WHERE status='pending' ORDER BY created_at DESC")
			rows = await cursor.fetchall()
			return [dict(r) for r in rows]

	async def create_subscription(self, telegram_id: int, order_id: int, server_location: str, months: int, remna_user_id: str, connection_key: str, expires_at: Optional[str]) -> int:
		async with aiosqlite.connect(self._path) as db:
			cursor = await db.execute(
				"INSERT INTO subscriptions (telegram_id, order_id, server_location, months, remna_user_id, connection_key, expires_at) "
				"VALUES (?, ?, ?, ?, ?, ?, ?)",
				(telegram_id, order_id, server_location, months, remna_user_id, connection_key, expires_at),
			)
			await db.commit()
			return cursor.lastrowid

	async def list_user_subscriptions(self, telegram_id: int) -> List[Dict[str, Any]]:
		async with aiosqlite.connect(self._path) as db:
			db.row_factory = aiosqlite.Row
			cursor = await db.execute(
				"SELECT * FROM subscriptions WHERE telegram_id=? ORDER BY created_at DESC",
				(telegram_id,),
			)
			rows = await cursor.fetchall()
			return [dict(r) for r in rows]
