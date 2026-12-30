"""Application configuration for Aura Atelier (FastAPI + PostgreSQL)."""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)

load_dotenv(BASE_DIR / ".env")


def configure_windows_libpq() -> None:
    """Point psycopg's pure-Python ctypes wrapper to the signed local PostgreSQL libpq.dll.

    Needed when Windows Smart App Control / Application Control blocks psycopg-binary's DLL.
    """
    if sys.platform != "win32":
        return
    pg_root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
    if not pg_root.exists():
        return
    for ver_dir in sorted(pg_root.iterdir(), reverse=True):
        bin_dir = ver_dir / "bin"
        if (bin_dir / "libpq.dll").exists():
            bin_str = str(bin_dir)
            if bin_str not in os.environ.get("PATH", ""):
                os.environ["PATH"] = f"{bin_str}{os.pathsep}{os.environ.get('PATH', '')}"
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(bin_str)
                except OSError:
                    pass
            os.environ.setdefault("PSYCOPG_IMPL", "python")
            return


configure_windows_libpq()


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = INSTANCE_DIR / ".secret_key"
    if key_file.exists():
        stored = key_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    return generated


class Settings:
    APP_NAME: str = "Aura Atelier"
    APP_ENV: str = os.environ.get("APP_ENV", "development")
    SECRET_KEY: str = _load_or_create_secret_key()
    DATABASE_URL: str = os.environ.get(
        "DATABASE_URL",
        "postgresql://aura:aura_secret@127.0.0.1:5432/aura_ecommerce",
    )
    DB_POOL_MIN_SIZE: int = int(os.environ.get("DB_POOL_MIN_SIZE", "1"))
    DB_POOL_MAX_SIZE: int = int(os.environ.get("DB_POOL_MAX_SIZE", "10"))
    CURRENCY_SYMBOL: str = "$"
    FREE_SHIPPING_THRESHOLD_CENTS: int = 15000  # $150.00
    FLAT_SHIPPING_CENTS: int = 1200             # $12.00
    ITEMS_PER_PAGE: int = 9
    SESSION_COOKIE_NAME: str = "aura_session"
    SESSION_MAX_AGE: int = 60 * 60 * 24 * 14    # 14 days
    HTTPS_ONLY: bool = APP_ENV == "production"


settings = Settings()
