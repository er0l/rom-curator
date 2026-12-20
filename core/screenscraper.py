"""ScreenScraper API v2 adapter with redacted errors and bounded requests.

No credential-bearing URL or raw provider response is persisted by this module.
"""

from collections import deque
import os
from pathlib import Path
import time

import httpx
from dotenv import load_dotenv

from core.media_provider import GameResult, ScraperError, StopScraping


API = "https://api.screenscraper.fr/api2/"
ENV_KEYS = {
    "devid": "SCREENSCRAPER_DEV_ID",
    "devpassword": "SCREENSCRAPER_DEV_PASSWORD",
    "ssid": "SCREENSCRAPER_USERNAME",
    "sspassword": "SCREENSCRAPER_PASSWORD",
}
RESOURCE_TYPES = {
    "image": "box-2D", "screenshot": "ss", "marquee": "wheel",
    "video": "video", "manual": "manuel",
}


def load_credentials(config: dict) -> dict[str, str]:
    for directory in (Path(config.get("_config_dir", Path.cwd())), Path.cwd()):
        candidate = directory / ".env"
        if candidate.is_file():
            load_dotenv(candidate, override=False)
            break
    values = {key: os.environ.get(env, "").strip() for key, env in ENV_KEYS.items()}
    missing = [ENV_KEYS[key] for key in ("devid", "devpassword") if not values[key]]
    if bool(values["ssid"]) != bool(values["sspassword"]):
        missing.append("SCREENSCRAPER_USERNAME and SCREENSCRAPER_PASSWORD must be set together")
    if missing:
        raise ValueError("Configure .env: " + ", ".join(missing))
    return {key: value for key, value in values.items() if value}


def _number(value: object) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _localized(items: object, key: str, preferred: list[str]) -> str:
    if not isinstance(items, list):
        return ""
    valid = [item for item in items if isinstance(item, dict) and item.get("text")]
    for code in preferred:
        for item in valid:
            if item.get(key) == code:
                return str(item["text"])
    return ""  # Do not silently substitute an unrelated language/region.


def normalize_game(game: dict, system_id: int, sha1: str,
                   languages: list[str], regions: list[str]) -> GameResult:
    """Accept only verified system/checksum associations, never fuzzy matches."""
    if _number((game.get("systeme") or {}).get("id")) != system_id:
        raise ScraperError("Provider returned a different system; association rejected")
    rom = game.get("rom") or {}
    if not isinstance(rom, dict) or str(rom.get("romsha1", "")).lower() != sha1.lower():
        raise ScraperError("Provider did not confirm the ROM checksum; association rejected")
    game_id = str(game.get("id", ""))
    if not game_id.isdigit():
        raise ScraperError("Provider returned an invalid game ID")
    metadata = {
        "name": _localized(game.get("noms"), "region", regions + ["ss"]),
        "desc": _localized(game.get("synopsis"), "langue", languages),
        "genre": _localized((game.get("genres") or {}).get("noms"), "langue", languages),
        "players": str(game.get("joueurs") or ""),
    }
    for source, target in (("developpeur", "developer"), ("editeur", "publisher")):
        value = game.get(source)
        metadata[target] = str(value.get("text") or "") if isinstance(value, dict) else str(value or "")
    date = _localized(game.get("dates"), "region", regions)
    if date:
        compact = date.replace("-", "")
        if compact.isdigit() and len(compact) in (4, 8):
            metadata["releasedate"] = compact + "T000000" if len(compact) == 8 else compact + "0101T000000"
    note = game.get("note")
    if isinstance(note, dict):
        note = note.get("text")
    try:
        metadata["rating"] = f"{min(1, max(0, float(note) / 20)):.2f}"
    except (TypeError, ValueError):
        pass
    media = {}
    offers = game.get("medias") or []
    if not isinstance(offers, list):
        raise ScraperError("Provider returned an unsupported media structure")
    for kind, provider_type in RESOURCE_TYPES.items():
        candidates = [item for item in offers if isinstance(item, dict)
                      and item.get("type") == provider_type]
        for region in regions + [""]:
            found = next((item for item in candidates if item.get("region", "") == region), None)
            if found:
                media[kind] = {"type": provider_type, "region": region,
                               "format": str(found.get("format", "")).lower()}
                break
    return GameResult(game_id, {key: value for key, value in metadata.items() if value}, media)


class ScreenScraper:
    def __init__(self, credentials: dict[str, str], client: httpx.Client,
                 *, delay: float = 1.0):
        self.client = client
        self.params = {**credentials, "softname": "rom-curator", "output": "json"}
        self.delay = max(0.0, delay)
        self.requests: deque[float] = deque()
        self.minute_limit = 1
        self.daily_left: int | None = None
        self.failed_left: int | None = None

    def before_request(self) -> None:
        if self.daily_left is not None and self.daily_left <= 0:
            raise StopScraping("ScreenScraper daily quota exhausted; resume after its reset")
        if self.failed_left is not None and self.failed_left <= 0:
            raise StopScraping("ScreenScraper failed-lookup quota exhausted")
        now = time.monotonic()
        while self.requests and now - self.requests[0] >= 60:
            self.requests.popleft()
        wait = max(0.0, self.delay - (now - self.requests[-1])) if self.requests else 0.0
        if len(self.requests) >= self.minute_limit:
            wait = max(wait, 60 - (now - self.requests[0]))
        if wait > 0:
            # A quota wait must not block the CLI for minutes without feedback.
            print(f"ScreenScraper rate limit: waiting {wait:.0f}s")
            time.sleep(min(wait, 60))
        self.requests.append(time.monotonic())
        if self.daily_left is not None:
            self.daily_left -= 1

    def _status(self, status: int) -> None:
        if status in (401, 403, 423, 426):
            raise StopScraping(f"ScreenScraper authorization/access rejected (HTTP {status})")
        if status in (429, 430, 431, 432):
            raise StopScraping(f"ScreenScraper quota reached (HTTP {status}); resume later")
        if status >= 400:
            raise ScraperError(f"ScreenScraper request failed (HTTP {status})")

    def request_json(self, endpoint: str, params: dict) -> dict:
        self.before_request()
        try:
            response = self.client.get(API + endpoint, params={**self.params, **params})
            if endpoint == "jeuInfos.php" and response.status_code == 404:
                if self.failed_left is not None:
                    self.failed_left -= 1
                return {}
            self._status(response.status_code)
            data = response.json().get("response", {})
        except (httpx.HTTPError, ValueError, AttributeError):
            raise ScraperError("ScreenScraper returned a transport error or invalid JSON") from None
        if not isinstance(data, dict):
            raise ScraperError("ScreenScraper returned an invalid response")
        self.update_limits(data.get("ssuser") or {})
        return data

    def update_limits(self, user: dict) -> None:
        minute = _number(user.get("maxrequestsperdmin"))
        if minute:
            self.minute_limit = minute
        maximum = _number(user.get("maxrequestsperday"))
        if maximum:
            remaining = maximum - _number(user.get("requeststoday"))
            self.daily_left = min(self.daily_left, remaining) if self.daily_left is not None else remaining
        maximum = _number(user.get("maxrequestskoperday"))
        if maximum:
            self.failed_left = maximum - _number(user.get("requestskotoday"))

    def check_account(self) -> None:
        self.request_json("ssuserInfos.php", {})

    def lookup(self, rom: Path, system_id: int, sha1: str,
               languages: list[str], regions: list[str]) -> GameResult | None:
        data = self.request_json("jeuInfos.php", {
            "systemeid": system_id, "romtype": "rom", "romnom": rom.name,
            "romtaille": rom.stat().st_size, "sha1": sha1.upper(),
        })
        game = data.get("jeu")
        if not game:
            return None
        return normalize_game(game, system_id, sha1, languages, regions)

    def media_params(self, game_id: str, system_id: int, offer: dict) -> tuple[str, dict]:
        kind = offer["type"]
        endpoint = {"video": "mediaVideoJeu.php", "manuel": "mediaManuelJeu.php"}.get(kind, "mediaJeu.php")
        identifier = kind + (f"({offer['region']})" if offer.get("region") else "")
        return endpoint, {**self.params, "systemeid": system_id, "jeuid": game_id, "media": identifier}
