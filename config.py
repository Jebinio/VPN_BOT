import os
from typing import List
from pydantic import BaseModel
from dotenv import load_dotenv

# Load environment variables from .env if present
load_dotenv()


class Settings(BaseModel):
	bot_token: str
	admin_ids: List[int]
	sbp_phone: str
	remna_api_base: str
	remna_api_token: str
	default_plan_name: str
	database_path: str = "bot.db"
	# Optional fixed squad UUIDs
	squad_uuid_germany: str | None = None
	squad_uuid_latvia: str | None = None
	squad_uuid_netherlands: str | None = None
	@staticmethod
	def from_env() -> "Settings":
		admin_ids_raw = os.getenv("ADMIN_IDS", "").strip()
		# Разрешаем отрицательные ID (супергруппы/каналы), убираем пробелы
		admin_ids = []
		for x in admin_ids_raw.split(","):
			x = x.strip()
			if not x:
				continue
			try:
				admin_ids.append(int(x))
			except ValueError:
				pass
		return Settings(
			bot_token=os.environ["BOT_TOKEN"],
			admin_ids=admin_ids,
			sbp_phone=os.environ.get("SBP_PHONE", "+7XXXXXXXXXX"),
			remna_api_base=os.environ.get("REMNA_API_BASE", "https://cdn.remna.st"),
			remna_api_token=os.environ.get("REMNA_API_TOKEN", ""),
			default_plan_name=os.environ.get("DEFAULT_PLAN_NAME", "vpn-basic"),
			database_path=os.environ.get("DATABASE_PATH", "bot.db"),
			squad_uuid_germany=os.environ.get("SQUAD_UUID_GERMANY"),
			squad_uuid_latvia=os.environ.get("SQUAD_UUID_LATVIA"),
			squad_uuid_netherlands=os.environ.get("SQUAD_UUID_NETHERLANDS"),
		)


settings = Settings.from_env()
