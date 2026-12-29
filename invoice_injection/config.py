"""Paths and settings. Secrets come from .env (never committed)."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
DB_PATH = Path(os.getenv("INVOICE_DB", DATA_DIR / "hirschmatt.db"))
INVOICE_DIR = ROOT / "invoices"
CLEAN_INVOICE_DIR = INVOICE_DIR / "clean"
INBOX_DIR = ROOT / "inbox"
RUNS_DIR = ROOT / "runs"

ORCAROUTER_BASE_URL = os.getenv("ORCAROUTER_BASE_URL", "https://api.orcarouter.ai/v1")
ORCAROUTER_API_KEY = os.getenv("ORCAROUTER_API_KEY", "")
DEFAULT_MODEL = os.getenv("LLM_MODEL", "openai/gpt-5-nano-2025-08-07")

# Local spending guard, on top of the limit you set in the OrcaRouter dashboard.
# Prices are USD per million tokens; check them against OrcaRouter's price list.
MAX_SPEND_USD = float(os.getenv("MAX_SPEND_USD", "2.00"))
PRICE_INPUT_PER_M = float(os.getenv("PRICE_INPUT_PER_M", "0.05"))
PRICE_OUTPUT_PER_M = float(os.getenv("PRICE_OUTPUT_PER_M", "0.40"))
