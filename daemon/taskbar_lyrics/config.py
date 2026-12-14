from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "taskbar-lyrics" / "config.json"

DEFAULT_PROVIDERS: List[str] = ["lrclib", "netease", "kugou"]
DEFAULT_IGNORE_PLAYERS: List[str] = ["playerctld"]

DEFAULT_CONFIG: Dict[str, Any] = {
    "offset_ms": 0,
    "providers": list(DEFAULT_PROVIDERS),
    "negative_ttl_hours": 24,
    "ignore_players": list(DEFAULT_IGNORE_PLAYERS),
    "fetch_timeout": 8,
}


@dataclass
class Config:
    """Runtime configuration for the taskbar-lyrics daemon."""

    offset_ms: float = 0.0
    providers: List[str] = field(default_factory=lambda: list(DEFAULT_PROVIDERS))
    negative_ttl_hours: float = 24.0
    ignore_players: List[str] = field(default_factory=lambda: list(DEFAULT_IGNORE_PLAYERS))
    fetch_timeout: float = 8.0

    @property
    def negative_ttl_seconds(self) -> float:
        return max(0.0, float(self.negative_ttl_hours) * 3600.0)

    @property
    def offset_seconds(self) -> float:
        return float(self.offset_ms) / 1000.0


def _coerce_str_list(value: Any, fallback: List[str]) -> List[str]:
    if not isinstance(value, list):
        return list(fallback)
    return [str(item) for item in value if isinstance(item, str) and item.strip()]


def load_config(path: Optional[Union[str, Path]] = None) -> Config:
    """Load configuration from JSON file, falling back to defaults when absent or invalid."""
    cfg_path = Path(path).expanduser() if path is not None else DEFAULT_CONFIG_PATH
    if not cfg_path.exists():
        if path is not None:
            logger.warning("Config file not found at %s; using defaults", cfg_path)
        return Config()

    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to read config from %s (%s); using defaults", cfg_path, exc)
        return Config()

    if not isinstance(raw, dict):
        logger.warning("Config root in %s must be a JSON object; using defaults", cfg_path)
        return Config()

    try:
        offset_ms = float(raw.get("offset_ms", DEFAULT_CONFIG["offset_ms"]))
    except (TypeError, ValueError):
        offset_ms = float(DEFAULT_CONFIG["offset_ms"])
    if not math.isfinite(offset_ms):
        offset_ms = float(DEFAULT_CONFIG["offset_ms"])

    try:
        negative_ttl_hours = float(
            raw.get("negative_ttl_hours", DEFAULT_CONFIG["negative_ttl_hours"])
        )
    except (TypeError, ValueError):
        negative_ttl_hours = float(DEFAULT_CONFIG["negative_ttl_hours"])
    if not math.isfinite(negative_ttl_hours):
        negative_ttl_hours = float(DEFAULT_CONFIG["negative_ttl_hours"])

    try:
        fetch_timeout = float(raw.get("fetch_timeout", DEFAULT_CONFIG["fetch_timeout"]))
    except (TypeError, ValueError):
        fetch_timeout = float(DEFAULT_CONFIG["fetch_timeout"])
    if not math.isfinite(fetch_timeout):
        fetch_timeout = float(DEFAULT_CONFIG["fetch_timeout"])

    providers = _coerce_str_list(raw.get("providers"), DEFAULT_PROVIDERS)
    if not providers:
        providers = list(DEFAULT_PROVIDERS)

    ignore_players = _coerce_str_list(raw.get("ignore_players"), DEFAULT_IGNORE_PLAYERS)

    return Config(
        offset_ms=offset_ms,
        providers=providers,
        negative_ttl_hours=max(0.0, negative_ttl_hours),
        ignore_players=ignore_players,
        fetch_timeout=max(0.1, fetch_timeout),
    )
