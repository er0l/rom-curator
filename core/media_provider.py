"""Provider-neutral acquisition results and errors safe for CLI output."""

from dataclasses import dataclass


class ScraperError(RuntimeError):
    """A provider failure without credentials, raw URLs or response bodies."""


class StopScraping(ScraperError):
    """Authorization or quota requires stopping the entire run."""


@dataclass
class GameResult:
    game_id: str
    metadata: dict[str, str]
    media: dict[str, dict[str, str]]
