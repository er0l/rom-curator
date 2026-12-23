"""ROMM-owned media normalization, exact matching and authenticated retrieval."""

import json
import os
import time
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx
from dotenv import load_dotenv

from core.media_download import download_url
from core.media_provider import GameResult, ScraperError, StopScraping
from core.dates import gamelist_year


RESOURCE_PREFIX = "/assets/romm/resources/"
MEDIA_PATHS = {
    "image": ("box2d_path",), "screenshot": ("screenshot_path",),
    "marquee": ("marquee_path", "logo_path"),
    "video": ("video_normalized_path", "video_path"),
    "manual": ("manual_path",),
}


def resource_path(value: object) -> str | None:
    """Normalize ROMM filesystem-relative paths, never upstream provider URLs."""
    if not isinstance(value, str) or not value:
        return None
    parts = urlsplit(value)
    path = parts.path
    if parts.username or parts.password or parts.query and any(
        token in parts.query.lower() for token in ("password", "token", "devid", "ssid", "apikey")
    ):
        return None
    if path.startswith("/romm/resources/roms/"):
        path = RESOURCE_PREFIX + path.removeprefix("/romm/resources/")
    elif path.startswith("roms/"):
        path = RESOURCE_PREFIX + path
    elif path.startswith("/roms/"):
        path = RESOURCE_PREFIX + path.lstrip("/")
    if not path.startswith(RESOURCE_PREFIX):
        return None
    if ".." in PurePosixPath(unquote(path)).parts or "\\" in unquote(path):
        return None
    # Cache-busting query strings are not needed to retrieve the resource.
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def extract_media(rom: dict) -> dict[str, dict[str, str]]:
    """Prefer ROMM's served paths over original ScreenScraper/IGDB URLs."""
    result = {}
    direct = {
        "image": rom.get("path_cover_large") or rom.get("path_cover_small"),
        "screenshot": next(iter(rom.get("merged_screenshots") or []), None),
        "video": rom.get("path_video"), "manual": rom.get("path_manual"),
    }
    for kind in MEDIA_PATHS:
        selected = resource_path(direct.get(kind))
        if selected is None:
            for source in ("ss_metadata", "gamelist_metadata", "launchbox_metadata"):
                metadata = rom.get(source) or {}
                if not isinstance(metadata, dict):
                    continue
                selected = next((p for key in MEDIA_PATHS[kind]
                                 if (p := resource_path(metadata.get(key)))), None)
                if selected:
                    break
        if selected:
            result[kind] = {"path": selected}
    return result


def result_from_record(record: dict) -> GameResult:
    """Use the normalized sync cache; tolerate databases from older versions."""
    media = json.loads(record.get("media_json") or "{}")
    if not media:
        media = extract_media({"path_cover_large": record.get("url_cover"),
                               "merged_screenshots": str(record.get("url_screenshots") or "").split(";")})
    metadata = {}
    for source, field in (("name", "name"), ("summary", "desc"), ("developer", "developer"),
                          ("publisher", "publisher"), ("genres", "genre"), ("player_count", "players")):
        if record.get(source):
            metadata[field] = str(record[source]).split(";")[0] if source == "genres" else str(record[source])
    date = gamelist_year(record.get("year"))
    if date:
        metadata["releasedate"] = date
    if record.get("total_rating") is not None:
        metadata["rating"] = f"{min(1, max(0, float(record['total_rating']) / 100)):.2f}"
    return GameResult(str(record["romm_id"]), metadata, media)


def matching_record(game, records: list[dict], systems: set[str]) -> dict | None:
    """Reject variant/path/size ambiguity rather than borrowing a parsed title."""
    candidates = [r for r in records if r.get("canonical_system") in systems
                  and r.get("fs_name") == game.rom.name]
    if len(candidates) > 1 and game.parent:
        parent = game.parent.strip("/")
        candidates = [r for r in candidates if str(r.get("fs_path") or "").rstrip("/").endswith("/" + parent)
                      or str(r.get("fs_path") or "").strip("/") == parent]
    if len(candidates) > 1:
        raise ScraperError("Multiple ROMM records match this local filename; resolve their path association first")
    if not candidates:
        return None
    record = candidates[0]
    size = record.get("fs_size_bytes")
    if size and int(size) != game.rom.stat().st_size:
        raise ScraperError("ROMM file size differs from the local ROM; association rejected")
    return record


class RommMedia:
    def __init__(self, base: str, token: str, client: httpx.Client, *, delay: float = 0):
        parsed = urlsplit(base)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("ROMM_URL must be an HTTP(S) base URL without credentials/query parameters")
        self.base = base.rstrip("/")
        self.origin = (parsed.scheme.lower(), parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
        self.client = client
        self.delay = min(60.0, max(0.0, delay))
        self.last_request = 0.0
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    @classmethod
    def from_config(cls, config: dict, client: httpx.Client):
        for directory in (Path(config.get("_config_dir", Path.cwd())), Path.cwd()):
            if (directory / ".env").is_file():
                load_dotenv(directory / ".env", override=False)
                break
        settings = config.get("romm") or {}
        base = str(os.environ.get("ROMM_URL") or settings.get("url") or "").rstrip("/")
        token = os.environ.get("ROMM_TOKEN") or ""
        if not base or not token:
            raise ValueError("Configure ROMM_URL and ROMM_TOKEN in .env")
        return cls(base, token, client, delay=float(settings.get("media_delay", 0.05)))

    def before_request(self) -> None:
        wait = self.delay - (time.monotonic() - self.last_request)
        if wait > 0:
            time.sleep(wait)
        self.last_request = time.monotonic()

    @staticmethod
    def check_status(status: int) -> None:
        if status in (401, 403):
            raise StopScraping(f"ROMM authorization failed (HTTP {status}); check ROMM_TOKEN permissions")
        if status == 429:
            raise StopScraping("ROMM rate limit reached; retry after the server's limit resets")
        if status != 200:
            raise ScraperError(f"ROMM request failed (HTTP {status})")

    def get_json(self, path: str, params: dict | None = None):
        self.before_request()
        try:
            response = self.client.get(self.base + path, params=params, headers=self.headers, follow_redirects=False)
            self.check_status(response.status_code)
            return response.json()
        except (httpx.HTTPError, ValueError):
            raise ScraperError("ROMM returned a transport error or invalid JSON") from None

    def lookup(self, game, slug_index: dict[str, str], systems: set[str], cached: dict | None) -> dict | None:
        from core.romm_sync import _flatten_rom
        if cached:
            data = self.get_json(f"/api/roms/{int(cached['romm_id'])}")
            if not isinstance(data, dict) or data.get("id") != int(cached["romm_id"]):
                raise ScraperError("ROMM returned an invalid ROM detail response")
            records = [_flatten_rom(data, slug_index, int(time.time()))]
        else:
            data = self.get_json("/api/roms", {"search_term": game.rom.name, "limit": 200,
                                               "with_provider_metadata": "true"})
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise ScraperError("ROMM returned an unsupported ROM listing")
            if len(data["items"]) >= 200:
                raise ScraperError("ROMM lookup has too many candidates; run romm-sync to resolve the full listing")
            records = [_flatten_rom(row, slug_index, int(time.time())) for row in data["items"]]
        return matching_record(game, records, systems)

    def resource_url(self, locator: str) -> str:
        normalized = resource_path(locator)
        if not normalized:
            raise ScraperError("Resource is not a ROMM-hosted media path")
        parsed = urlsplit(normalized)
        if parsed.netloc:
            if (parsed.scheme.lower(), parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)) != self.origin:
                raise ScraperError("External media URL rejected; media must be fetched by ROMM first")
            return normalized
        return self.base + normalized

    def download(self, kind: str, offer: dict, destination: Path, max_bytes: int) -> Path:
        self.before_request()
        return download_url(self.client, self.resource_url(offer["path"]), kind, destination,
                            max_bytes, headers=self.headers, status_check=self.check_status)
