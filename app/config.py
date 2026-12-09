"""Configuration lue depuis l'environnement / le fichier .env."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Europe/Zurich")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "oui", "on")


DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'veille.db'}")

APP_USERNAME = os.getenv("APP_USERNAME", "")
APP_PASSWORD = os.getenv("APP_PASSWORD", "")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

USE_BROWSER_FALLBACK = _bool("USE_BROWSER_FALLBACK", True)

AMAZON_CREDENTIAL_ID = os.getenv("AMAZON_CREDENTIAL_ID", "")
AMAZON_CREDENTIAL_SECRET = os.getenv("AMAZON_CREDENTIAL_SECRET", "")
AMAZON_PARTNER_TAG = os.getenv("AMAZON_PARTNER_TAG", "")
AMAZON_MARKETPLACES = [m.strip().lower() for m in os.getenv("AMAZON_MARKETPLACES", "amazon.de,amazon.fr").split(",") if m.strip()]
AMAZON_API_VERSION = os.getenv("AMAZON_API_VERSION", "2.2")

DEFAULT_SCAN_TIMES = "08:00,12:00,17:00,21:00"
