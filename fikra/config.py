"""Read config.toml (settings) and .env (secrets)."""

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.toml"
ENV_PATH = PROJECT_ROOT / ".env"
DATA_DIR = PROJECT_ROOT / "data"


class ConfigError(Exception):
    """A setting is missing or wrong. The message says how to fix it."""


@dataclass(frozen=True)
class Topic:
    id: str
    name: str
    hashtag: str
    ideas: str


@dataclass(frozen=True)
class Config:
    quiet_start: int
    quiet_end: int
    timezone: str
    min_minutes_between: int
    writer_models: tuple[str, ...]
    checker_models: tuple[str, ...]
    topics: tuple[Topic, ...]


def load_config(path: Path | str = CONFIG_PATH) -> Config:
    path = Path(path)
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path.name} not found in {path.parent}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name} is not valid TOML: {exc}") from None

    schedule = raw.get("schedule", {})
    ai = raw.get("ai", {})
    quiet_start = schedule.get("quiet_start", 23)
    quiet_end = schedule.get("quiet_end", 8)
    for name, value in (("quiet_start", quiet_start), ("quiet_end", quiet_end)):
        if not isinstance(value, int) or not 0 <= value <= 23:
            raise ConfigError(f"[schedule] {name} must be an hour from 0 to 23.")
    gap = schedule.get("min_minutes_between", 50)
    if not isinstance(gap, int) or gap < 0:
        raise ConfigError("[schedule] min_minutes_between must be a whole number >= 0.")

    writer_models = _model_list(ai, "writer_models")
    checker_models = _model_list(ai, "checker_models")

    topics = []
    for item in raw.get("topics", []):
        try:
            topics.append(Topic(id=str(item["id"]), name=str(item["name"]),
                                hashtag=str(item.get("hashtag", "")), ideas=str(item.get("ideas", ""))))
        except KeyError as exc:
            raise ConfigError(f"Every [[topics]] entry needs {exc}.") from None
    if not topics:
        raise ConfigError("Add at least one [[topics]] entry to config.toml.")
    if len({t.id for t in topics}) != len(topics):
        raise ConfigError("Two [[topics]] entries have the same id.")

    return Config(
        quiet_start=quiet_start, quiet_end=quiet_end,
        timezone=str(schedule.get("timezone", "")).strip(), min_minutes_between=gap,
        writer_models=writer_models, checker_models=checker_models,
        topics=tuple(topics),
    )


def _model_list(section: dict, key: str) -> tuple[str, ...]:
    value = section.get(key, [])
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value or not all(isinstance(m, str) and m.strip() for m in value):
        raise ConfigError(f'[ai] {key} must be a list of Gemini model names, e.g. ["gemini-3.8-flash"].')
    return tuple(dict.fromkeys(m.strip() for m in value))


def load_env_file(path: Path | str = ENV_PATH) -> dict[str, str]:
    """Parse KEY=VALUE lines. Missing file = {}. Real environment variables win (see get_secret)."""
    path = Path(path)
    if not path.exists():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def get_secret(name: str, env_values: dict[str, str], required: bool = True) -> str | None:
    value = (os.environ.get(name) or env_values.get(name) or "").strip()
    if not value and required:
        raise ConfigError(f"{name} is not set. Put it in .env (see .env.example) "
                          "or, on GitHub, in the repository's Secrets.")
    return value or None
