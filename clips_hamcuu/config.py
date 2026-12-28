"""Runtime paths, .env loading, cache redirection to drive D:, and secret redaction."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROJECT_ROOT / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
CASCADE_PATH = ASSETS_DIR / "haarcascade_frontalface_default.xml"
JOBS_DIR = PROJECT_ROOT / "jobs"
REVIEWS_DIR = PROJECT_ROOT / "reviews"
REVIEWS_JSONL_PATH = REVIEWS_DIR / "reviews.jsonl"
MEMORY_SUMMARY_PATH = REVIEWS_DIR / "memory_summary.md"
CACHE_DIR = PROJECT_ROOT / ".cache"
HF_CACHE_DIR = CACHE_DIR / "hf"
TMP_CACHE_DIR = CACHE_DIR / "tmp"
XDG_CACHE_DIR = CACHE_DIR / "xdg"
DEFAULT_COOKIES_PATH = PROJECT_ROOT / "cookies.txt"

_ENV_LOADED = False
_KNOWN_SECRET_ENV_KEYS = (
    "GEMINI_API_KEY",
    "SUPADATA_API_KEYS",
    "PROXY_URL",
    "WEBSHARE_PROXY",
    "WEBSHARE_USERNAME",
    "WEBSHARE_PASSWORD",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "ALL_PROXY",
)


def apply_windows_compat_patches() -> None:
    """Apply Python 3.14 Windows hotfixes for Unix RTLD flags and os.uname used by yt-dlp plugins."""
    for flag in (
        "RTLD_LAZY",
        "RTLD_NOW",
        "RTLD_GLOBAL",
        "RTLD_LOCAL",
        "RTLD_NODELETE",
        "RTLD_NOLOAD",
        "RTLD_DEEPBIND",
    ):
        if not hasattr(os, flag):
            setattr(os, flag, 1)

    if not hasattr(os, "uname"):
        from collections import namedtuple

        uname_result = namedtuple("UnameResult", ["sysname", "nodename", "release", "version", "machine"])
        os.uname = lambda: uname_result("Windows", "localhost", "10", "10.0", "AMD64")  # type: ignore[attr-defined]


def configure_cache_env() -> None:
    """Keep HuggingFace / Whisper / XDG / temp caches on drive D: instead of C:."""
    ensure_runtime_dirs()
    os.environ.setdefault("HF_HOME", str(HF_CACHE_DIR))
    os.environ.setdefault("HUGGINGFACE_HUB_CACHE", str(HF_CACHE_DIR / "hub"))
    os.environ.setdefault("XDG_CACHE_HOME", str(XDG_CACHE_DIR))
    os.environ.setdefault("TMPDIR", str(TMP_CACHE_DIR))


def ensure_runtime_dirs() -> None:
    for d in (JOBS_DIR, REVIEWS_DIR, CACHE_DIR, HF_CACHE_DIR, TMP_CACHE_DIR, XDG_CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_env(force: bool = False) -> None:
    global _ENV_LOADED
    if _ENV_LOADED and not force:
        return
    load_dotenv(PROJECT_ROOT / ".env")
    load_dotenv()
    _ENV_LOADED = True


def get_api_key(override: str | None = None) -> str:
    load_env()
    return (override or os.environ.get("GEMINI_API_KEY") or "").strip()


def get_supadata_keys() -> list[str]:
    load_env()
    raw = os.environ.get("SUPADATA_API_KEYS", "")
    keys: list[str] = []
    for item in re.split(r"[\s,;]+", raw):
        cleaned = item.strip()
        if cleaned:
            keys.append(cleaned)
    return list(dict.fromkeys(keys))


def get_proxy_url(override: str | None = None) -> str | None:
    load_env()
    if override and override.strip():
        return override.strip()
    for key in ("PROXY_URL", "WEBSHARE_PROXY", "HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"):
        val = os.environ.get(key, "").strip()
        if val:
            return val
    ws_user = os.environ.get("WEBSHARE_USERNAME", "").strip()
    ws_pass = os.environ.get("WEBSHARE_PASSWORD", "").strip()
    if ws_user and ws_pass:
        ws_locations_raw = os.environ.get("WEBSHARE_LOCATIONS", "").strip()
        loc_suffix = "".join(f"-{loc.strip().upper()}" for loc in ws_locations_raw.split(",") if loc.strip())
        user_clean = ws_user[:-7] if ws_user.endswith("-rotate") else ws_user
        return f"http://{user_clean}{loc_suffix}-rotate:{ws_pass}@p.webshare.io:80"
    return None


def get_effective_cookies_path(override: str | None = None) -> Path | None:
    load_env()
    candidates: list[Path] = []
    if override and override.strip():
        candidates.append(Path(override.strip()))
    env_cookies = os.environ.get("COOKIES_PATH", "").strip()
    if env_cookies:
        candidates.append(Path(env_cookies))
    candidates.append(DEFAULT_COOKIES_PATH)

    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def redact_secret_text(text: str) -> str:
    """Mask known API keys, bearer tokens, and proxy user:pass credentials in logs or error text."""
    if not text:
        return text
    out = text
    # Mask explicit env values (length >= 6 to avoid clobbering ordinary short words)
    for key in _KNOWN_SECRET_ENV_KEYS:
        val = os.environ.get(key, "")
        if not val:
            continue
        for piece in re.split(r"[\s,;]+", val):
            piece = piece.strip()
            if len(piece) >= 6:
                out = out.replace(piece, "[REDACTED]")
    # Mask Gemini API keys (AIza...)
    out = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[REDACTED_KEY]", out)
    # Mask URL credentials http(s)://user:pass@host
    out = re.sub(r"(https?|socks5h?)://([^:/@\s]+):([^@/\s]+)@", r"\1://[REDACTED]@", out)
    # Mask Bearer tokens
    out = re.sub(r"(?i)(bearer\s+)[0-9A-Za-z_\-\.=]{12,}", r"\1[REDACTED]", out)
    return out


def get_disk_free_gb(path: Path | None = None) -> float:
    target = path or PROJECT_ROOT
    usage = shutil.disk_usage(str(target))
    return round(usage.free / (1024 ** 3), 2)
