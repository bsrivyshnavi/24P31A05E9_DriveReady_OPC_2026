import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"
load_dotenv(ENV_FILE, override=False)

APP_NAME = "GiftSphere AI"
DATABASE = ROOT / "data" / "giftsphere.db"
CATALOGUE = ROOT / "data" / "products.csv"
INVOICES = ROOT / "invoices"
REPORTS = ROOT / "reports"
CURRENCY = "INR"
TIMEZONE = ZoneInfo("Asia/Kolkata")
BUSINESS_NAME = os.getenv("BUSINESS_NAME", APP_NAME)
BUSINESS_ADDRESS = os.getenv("BUSINESS_ADDRESS", "Rajahmundry, Andhra Pradesh")
BUSINESS_CONTACT = os.getenv("BUSINESS_CONTACT", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "").strip()
MODE = os.getenv("APP_MODE", "customer").strip().lower()
LOW_STOCK_THRESHOLD = os.getenv("LOW_STOCK_THRESHOLD", "5")
LLM_TEMPERATURE = 0
GROQ_URL = "https://api.groq.com"


def groq_configuration_issue():
    if not GROQ_API_KEY and not GROQ_MODEL:
        return "Set GROQ_API_KEY and GROQ_MODEL in the project .env to enable Groq."
    if not GROQ_API_KEY:
        return "GROQ_API_KEY is missing. Add it to the project .env."
    if not GROQ_MODEL:
        return "GROQ_MODEL is missing. Set an active tool-calling model ID in the project .env."
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,119}", GROQ_MODEL) or GROQ_MODEL.startswith("gsk_"):
        return "GROQ_MODEL must contain a Groq model ID, such as openai/gpt-oss-20b."
    return None


def validate(server_address):
    if MODE not in ("customer", "owner"):
        raise ValueError("Set APP_MODE to customer or owner.")
    if MODE == "owner" and server_address != "127.0.0.1":
        raise ValueError("Start owner mode with --server.address 127.0.0.1.")
    if not LOW_STOCK_THRESHOLD.isdecimal() or len(LOW_STOCK_THRESHOLD) > 7:
        raise ValueError("Set LOW_STOCK_THRESHOLD to a non-negative whole number.")


def now():
    return datetime.now(TIMEZONE)


def require_owner():
    if MODE != "owner":
        raise PermissionError("This operation requires private owner mode.")


def checkpoint_path():
    return DATABASE.with_suffix(".checkpoints.sqlite")


def startup_info():
    model = GROQ_MODEL if groq_configuration_issue() is None else "(unconfigured)"
    return (
        f"GiftSphere AI startup mode: {MODE}",
        f"GiftSphere AI database: {DATABASE.resolve()}",
        f"GiftSphere AI checkpoints: {checkpoint_path().resolve()}",
        f"GiftSphere AI model: {model}",
    )


def prepare_directories():
    for directory in (DATABASE.parent, INVOICES, REPORTS):
        directory.mkdir(parents=True, exist_ok=True)
