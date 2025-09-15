from typing import Optional, Tuple, List, Dict, Any
import httpx
import logging
from datetime import datetime
import random
import string
from calendar import monthrange


class RemnaApiClient:
    def __init__(self, base_url: str, api_token: str):
        self._base_url = self._normalize_base(base_url)
        self._api_token = api_token
        self._client = httpx.AsyncClient(timeout=20.0)

    @staticmethod
    def _normalize_base(base_url: str) -> str:
        """Normalize base URL to root (without trailing /api or /api/v1)."""
        url = base_url.rstrip("/")
        for suffix in ("/api",):
            if url.endswith(suffix):
                url = url[: -len(suffix)]
                break
        return url

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._api_token}",
            "Content-Type": "application/json",
        }

    def _headers_api_key(self) -> dict:
        return {
            "X-API-Key": self._api_token,
            "Content-Type": "application/json",
        }

    async def close(self) -> None:
        await self._client.aclose()

    async def _post_with_fallback(self, paths: List[str], json: dict) -> httpx.Response:
        last_exc: Optional[Exception] = None
        for path in paths:
            url = f"{self._base_url}{path}"
            try:
                resp = await self._client.post(url, json=json, headers=self._headers())
                if resp.status_code == 401:
                    logging.warning("Remna POST %s got 401 with Bearer; retrying with X-API-Key", url)
                    resp = await self._client.post(url, json=json, headers=self._headers_api_key())
                if resp.status_code >= 400:
                    logging.error("Remna POST %s failed: %s %s", url, resp.status_code, resp.text)
                    resp.raise_for_status()
                return resp
            except Exception as e:
                last_exc = e
                logging.warning("POST fallback next path due to error on %s: %s", url, e)
        if last_exc:
            raise last_exc

    async def _get_with_fallback(self, paths: List[str]) -> httpx.Response:
        last_exc: Optional[Exception] = None
        for path in paths:
            url = f"{self._base_url}{path}"
            try:
                resp = await self._client.get(url, headers=self._headers())
                if resp.status_code == 401:
                    logging.warning("Remna GET %s got 401 with Bearer; retrying with X-API-Key", url)
                    resp = await self._client.get(url, headers=self._headers_api_key())
                if resp.status_code >= 400:
                    logging.error("Remna GET %s failed: %s %s", url, resp.status_code, resp.text)
                    resp.raise_for_status()
                return resp
            except Exception as e:
                last_exc = e
                logging.warning("GET fallback next path due to error on %s: %s", url, e)
        if last_exc:
            raise last_exc

    @staticmethod
    def _add_months(dt: datetime, months: int) -> datetime:
        year = dt.year + (dt.month - 1 + months) // 12
        month = (dt.month - 1 + months) % 12 + 1
        day = min(dt.day, monthrange(year, month)[1])
        return dt.replace(year=year, month=month, day=day)

    @staticmethod
    def _generate_short_uuid(length: int = 8) -> str:
        return ''.join(random.choices(string.ascii_lowercase + string.digits, k=length))

    async def create_user_and_get_key(
        self,
        telegram_id: int,
        server_location: str,
        months: int,
        default_plan_name: str,
        squad_uuid: Optional[str] = None,
    ) -> Tuple[str, str, str]:
        """
        Создаёт пользователя и возвращает (shortUuid, subscriptionUrl, expireAt)
        """
        now_utc = datetime.utcnow().replace(microsecond=0)
        expires_dt = self._add_months(now_utc, months)
        expires_at_iso = expires_dt.isoformat() + "Z"

        # генерируем shortUuid случайно
        short_uuid = self._generate_short_uuid()

        payload: Dict[str, Any] = {
            "username": f"tg_{telegram_id}",
            "status": "ACTIVE",
            "shortUuid": short_uuid,
            "trafficLimitBytes": 0,
            "trafficLimitStrategy": "NO_RESET",
            "expireAt": expires_at_iso,
            "description": f"Auto via bot. Location: {server_location}; months: {months}; plan: {default_plan_name}",
        }

        if squad_uuid:
            payload["activeInternalSquads"] = [squad_uuid]

        # создаём пользователя
        resp = await self._post_with_fallback(paths=["/api/users"], json=payload)
        data = resp.json()
        obj = data.get("response", data)
        short_uuid = str(obj.get("shortUuid"))

        if not short_uuid:
            raise ValueError(f"No shortUuid found in response: {data}")

        # получаем subscriptionUrl
        resp_sub = await self._get_with_fallback(paths=[f"/api/sub/{short_uuid}/info"])
        sub_data = resp_sub.json()
        if "response" in sub_data and isinstance(sub_data["response"], dict):
            sub_data = sub_data["response"]
        subscription_url = sub_data.get("subscriptionUrl") or sub_data.get("url") or sub_data.get("subscription_url") or ""

        return short_uuid, subscription_url, expires_at_iso

    async def get_internal_squads(self) -> List[Dict[str, Any]]:
        """Получить список внутренних сквадов"""
        resp = await self._get_with_fallback(paths=["/api/internal-squads"])
        data = resp.json()
        if isinstance(data, list):
            return data
        return data.get("data", []) if isinstance(data, dict) else []

    async def resolve_squad_uuid_by_name(self, squad_name: str) -> Optional[str]:
        """Найти UUID сквада по имени"""
        squads = await self.get_internal_squads()
        for s in squads:
            name = s.get("name") or s.get("title")
            uuid = s.get("id") or s.get("uuid")
            if name == squad_name and uuid:
                return str(uuid)
        return None

    async def assign_user_to_squad(self, remna_user_id: str, squad_name: str) -> None:
        """Назначить пользователя в сквад по имени"""
        payload = {"squad": squad_name}
        await self._post_with_fallback(paths=[f"/api/users/{remna_user_id}/assign"], json=payload)

    async def get_subscription_url(self, short_uuid: str) -> str:
        """Получить URL подписки по shortUuid"""
        resp = await self._get_with_fallback(paths=[f"/api/sub/{short_uuid}/info"])
        data = resp.json()
        if "response" in data and isinstance(data["response"], dict):
            data = data["response"]
        subscription_url = data.get("subscriptionUrl") or data.get("url") or data.get("subscription_url") or ""
        return subscription_url
