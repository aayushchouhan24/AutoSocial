"""Twitch Helix API (optional — needs TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET)."""
import time
from datetime import datetime, timezone

import httpx

from .config import TWITCH_CLIENT_ID, TWITCH_CLIENT_SECRET
from .events import log

HELIX = "https://api.twitch.tv/helix"


class Helix:
    def __init__(self):
        self.enabled = bool(TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET)
        self._token = None
        self._token_exp = 0
        self._client = httpx.AsyncClient(timeout=20)
        self._game_ids = {}
        self._user_ids = {}

    async def _auth(self):
        if self._token and time.time() < self._token_exp - 300:
            return
        r = await self._client.post("https://id.twitch.tv/oauth2/token", params={
            "client_id": TWITCH_CLIENT_ID, "client_secret": TWITCH_CLIENT_SECRET,
            "grant_type": "client_credentials"})
        r.raise_for_status()
        j = r.json()
        self._token, self._token_exp = j["access_token"], time.time() + j["expires_in"]

    async def get(self, path, params):
        if not self.enabled:
            return []
        await self._auth()
        r = await self._client.get(f"{HELIX}/{path}", params=params, headers={
            "Client-ID": TWITCH_CLIENT_ID, "Authorization": f"Bearer {self._token}"})
        if r.status_code == 401:
            self._token = None
            await self._auth()
            r = await self._client.get(f"{HELIX}/{path}", params=params, headers={
                "Client-ID": TWITCH_CLIENT_ID, "Authorization": f"Bearer {self._token}"})
        r.raise_for_status()
        return r.json().get("data", [])

    async def streams_for(self, logins):
        out = {}
        logins = list(logins)
        for i in range(0, len(logins), 100):
            chunk = logins[i:i + 100]
            for s in await self.get("streams", [("user_login", l) for l in chunk] + [("first", 100)]):
                out[s["user_login"].lower()] = s
                self._user_ids[s["user_login"].lower()] = s["user_id"]
        return out

    async def game_id(self, name):
        if name in self._game_ids:
            return self._game_ids[name]
        d = await self.get("games", {"name": name})
        gid = d[0]["id"] if d else None
        self._game_ids[name] = gid
        if not gid:
            log(f"Twitch category not found: {name!r}", "warn")
        return gid

    async def top_streams(self, game_name, n, language=None):
        gid = await self.game_id(game_name)
        if not gid:
            return []
        params = [("game_id", gid), ("first", max(1, min(100, n)))]
        langs = language if isinstance(language, (list, tuple)) else [language] if language else []
        params += [("language", l.strip()) for l in langs if l and l.strip()]   # several languages allowed
        data = await self.get("streams", params)
        for s in data:
            self._user_ids[s["user_login"].lower()] = s["user_id"]
        return data

    async def user_id(self, login):
        if login in self._user_ids:
            return self._user_ids[login]
        d = await self.get("users", {"login": login})
        if d:
            self._user_ids[login] = d[0]["id"]
            return d[0]["id"]
        return None

    async def recent_clips(self, login, since_ts):
        uid = await self.user_id(login)
        if not uid:
            return []
        started = datetime.fromtimestamp(since_ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return await self.get("clips", {"broadcaster_id": uid, "started_at": started, "first": 20})
