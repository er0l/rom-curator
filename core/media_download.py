"""Stream media into verified, bounded temporary files and publish without clobbering."""

import os
from pathlib import Path
import tempfile
import time
import zlib
from itertools import chain

import httpx

from core.media_provider import ScraperError


def detect_format(header: bytes, kind: str) -> str:
    if kind == "manual" and header.startswith(b"%PDF-"):
        return ".pdf"
    if kind == "video":
        if header[4:8] == b"ftyp":
            return ".mp4"
        if header.startswith(b"\x1aE\xdf\xa3"):
            return ".mkv"
        if header.startswith(b"RIFF") and header[8:12] == b"AVI ":
            return ".avi"
    if kind in ("image", "screenshot", "marquee", "thumbnail", "fanart"):
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return ".png"
        if header.startswith(b"\xff\xd8\xff"):
            return ".jpg"
    raise ScraperError(f"Response is not a supported {kind} file")


def download_media(provider, system_id: int, game_id: str,
                   kind: str, offer: dict, destination: Path, max_bytes: int) -> Path:
    """Destination is a basename; the verified response determines its extension."""
    from core.screenscraper import API
    endpoint, params = provider.media_params(game_id, system_id, offer)
    provider.before_request()
    return download_url(provider.client, API + endpoint, kind, destination, max_bytes,
                        params=params, status_check=provider._status, follow_redirects=True)


def download_url(client: httpx.Client, url: str, kind: str, destination: Path,
                 max_bytes: int, *, params: dict | None = None,
                 headers: dict | None = None, status_check=None,
                 follow_redirects: bool = False) -> Path:
    """Publish a verified download; authenticated ROMM requests reject redirects."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".scrape-", suffix=".part", dir=destination.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            try:
                with client.stream("GET", url, params=params, headers=headers,
                                   follow_redirects=follow_redirects) as response:
                    if status_check:
                        status_check(response.status_code)
                    if response.status_code != 200:
                        raise ScraperError("Provider did not return media")
                    size = 0
                    received = 0
                    started = time.monotonic()
                    header = bytearray()
                    chunks = response.iter_bytes(64 * 1024)
                    first = next(chunks, b"")
                    # Some ROMM resource files retain a gzip wrapper without an
                    # HTTP Content-Encoding header. Validate the decoded format.
                    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if first.startswith(b"\x1f\x8b") else None
                    for chunk in chain([first], chunks):
                        if time.monotonic() - started > 300:
                            raise ScraperError("Media download exceeded its five-minute time limit")
                        received += len(chunk)
                        if received > max_bytes:
                            raise ScraperError(f"Media exceeds configured byte limit ({max_bytes})")
                        if decoder:
                            try:
                                chunk = decoder.decompress(chunk, max_bytes - size + 1)
                            except zlib.error:
                                raise ScraperError("Compressed media response is invalid") from None
                        size += len(chunk)
                        if size > max_bytes:
                            raise ScraperError(f"Media exceeds configured byte limit ({max_bytes})")
                        if len(header) < 512:
                            header.extend(chunk[:512 - len(header)])
                        handle.write(chunk)
                    if decoder and (not decoder.eof or decoder.unused_data):
                        raise ScraperError("Compressed media response is truncated or contains trailing data")
                    extension = detect_format(bytes(header), kind)
                    if size < 16:
                        raise ScraperError("Media response is empty or truncated")
            except httpx.HTTPError:
                raise ScraperError("Media transport failed; retry this item on the next run") from None
            handle.flush()
            os.fsync(handle.fileno())
        final = destination.with_name(destination.name + extension)
        os.chmod(temporary, 0o644)
        # Same-filesystem link is atomic and fails if another writer won the race.
        os.link(temporary, final)
        return final
    finally:
        Path(temporary).unlink(missing_ok=True)
