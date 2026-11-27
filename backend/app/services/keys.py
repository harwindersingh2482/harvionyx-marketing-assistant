"""API keys entered in the app (Settings → API keys), saved on this computer.

They go into the `.env` file in the data folder, which Settings already reads, so a saved key
works on the next request with no restart. Values are never sent back to the browser in full.
A real environment variable with the same name still wins over the file.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from app.config import DATA_DIR, get_settings


def _field(name: str, label: str, group: str, help_text: str, *, masked: bool) -> dict:
    """One row on the API keys screen. `masked` rows are shown as password fields and previewed
    as ••••1234; the others are plain IDs or URLs and shown in full."""
    return {"name": name, "label": label, "group": group, "secret": masked, "help": help_text}


FIELDS: list[dict] = [
    _field("GROQ_API_KEY", "Groq API key", "AI writer",
           "Free tier. console.groq.com → API Keys.", masked=True),
    _field("GEMINI_API_KEY", "Google Gemini API key", "AI writer",
           "Free tier. aistudio.google.com → Get API key.", masked=True),
    _field("OPENAI_API_KEY", "OpenAI API key", "AI writer",
           "Paid. Used only if the free providers fail.", masked=True),
    _field("ANTHROPIC_API_KEY", "Anthropic API key", "AI writer",
           "Paid. Used only if the others fail.", masked=True),
    _field("YOUTUBE_API_KEY", "YouTube Data API key", "YouTube",
           "Free. Google Cloud console → enable YouTube Data API v3 → Credentials.", masked=True),
    _field("META_ACCESS_TOKEN", "Meta access token", "Instagram",
           "Long-lived token from a Meta app with instagram_basic and instagram_manage_insights.",
           masked=True),
    _field("INSTAGRAM_BUSINESS_ACCOUNT_ID", "Instagram business account ID", "Instagram",
           "The numeric ID of your Instagram Business or Creator account.", masked=False),
    _field("LINKEDIN_ACCESS_TOKEN", "LinkedIn access token", "LinkedIn",
           "Needs LinkedIn Community Management API approval.", masked=True),
    _field("LINKEDIN_ORG_ID", "LinkedIn organization ID", "LinkedIn",
           "The number in your company page admin URL.", masked=False),
    _field("TAVILY_API_KEY", "Tavily API key", "Web search",
           "Free tier. Used to discover competitors automatically.", masked=True),
    _field("SERPER_API_KEY", "Serper API key", "Web search",
           "Free tier. Alternative to Tavily.", masked=True),
    _field("BOT_CONTACT_URL", "Your website", "General",
           "Sent to Wikipedia and news feeds so they know who is calling.", masked=False),
]
NAMES = {f["name"] for f in FIELDS}
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")
_BAD_VALUE = re.compile(r"[\s\"'#\\]")


def env_path() -> Path:
    return DATA_DIR / ".env"


def _read_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _LINE.match(line)
        if m:
            out[m.group(1)] = line.split("=", 1)[1].strip().strip("\"'")
    return out


def _preview(value: str) -> str:
    return f"••••{value[-4:]}" if len(value) >= 12 else "••••"


def describe() -> dict:
    """What the Settings page shows: which keys are set and where, never full secret values."""
    saved = _read_file(env_path())
    s = get_settings()
    items = []
    for f in FIELDS:
        env_value = os.environ.get(f["name"], "").strip()
        current = str(getattr(s, f["name"].lower(), "") or "")
        source = "system" if env_value else "app" if saved.get(f["name"]) else "other" if current else None
        item = {**f, "set": bool(current), "source": source}
        if current:
            item["preview"] = _preview(current) if f["secret"] else current
        items.append(item)
    return {"path": str(env_path()), "items": items}


def validate(values: dict[str, str]) -> dict[str, str]:
    clean: dict[str, str] = {}
    for name, raw in values.items():
        if name not in NAMES:
            raise ValueError(f"{name} is not a setting you can change here")
        value = (raw or "").strip()
        if len(value) > 4000 or _BAD_VALUE.search(value):
            raise ValueError(f"{name}: paste the key only, without spaces, quotes or line breaks")
        clean[name] = value
    return clean


def save(values: dict[str, str]) -> dict:
    """Write keys into the data-folder .env. Blank value = remove. Other lines are kept as they are."""
    clean = validate(values)
    path = env_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    kept: list[str] = []
    for line in lines:
        m = _LINE.match(line)
        if m and m.group(1) in clean:
            continue
        kept.append(line)
    kept += [f"{k}={v}" for k, v in clean.items() if v]
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)  # owner-only where the OS supports it
    except OSError:  # pragma: no cover
        pass
    tmp.replace(path)
    get_settings.cache_clear()  # hub and LLM router read settings per request, so keys apply at once
    return describe()
