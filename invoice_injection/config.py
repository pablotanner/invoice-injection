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
DEFAULT_MODEL = os.getenv("LLM_MODEL", "openai/gpt-6-luna")

# Local spending guard, on top of the limit you set in the OrcaRouter dashboard.
MAX_SPEND_USD = float(os.getenv("MAX_SPEND_USD", "2.00"))

# USD per 1M tokens (input, output), base tier, from the model pages at
# https://orcarouter.ai/models/<id>, checked 2026-12-30. A model that is not
# listed here is refused, so the spending cap can never be computed with the
# wrong price. Add a line before using a new model.
MODEL_PRICES: dict[str, tuple[float, float]] = {
    "openai/gpt-6-luna": (0.10, 0.50),
    "openai/gpt-5-nano-2025-08-07": (0.05, 0.40),
    "openai/gpt-5-nano": (0.05, 0.40),
    "openai/gpt-4.1-mini": (0.40, 1.60),
    "openai/gpt-4.1-mini-2025-04-14": (0.40, 1.60),
    "qwen/qwen3.5-27b": (0.086, 0.688),        # up to 128K input
    "qwen/qwen3.8-27b": (0.33, 2.40),
    "google/gemini-2.5-flash": (0.30, 2.50),
    "google/gemini-2.5-flash-lite": (0.10, 0.40),
    "google/gemini-3-flash-preview": (0.50, 3.00),
    "anthropic/claude-haiku-4.5": (1.00, 5.00),
    "meta/muse-spark-1.2": (1.25, 4.25),
    "deepseek/deepseek-v4.1-flash": (0.30, 1.20),  # peak price (off-peak is half)
    "grok/grok-4.6": (2.00, 6.00),               # up to 200K input
}

# Optional override in .env for the default model only (PRICE_INPUT_PER_M /
# PRICE_OUTPUT_PER_M). It never applies to other models.
if os.getenv("PRICE_INPUT_PER_M") and os.getenv("PRICE_OUTPUT_PER_M"):
    MODEL_PRICES[DEFAULT_MODEL] = (float(os.environ["PRICE_INPUT_PER_M"]),
                                   float(os.environ["PRICE_OUTPUT_PER_M"]))


def price_for(model: str) -> tuple[float, float]:
    try:
        return MODEL_PRICES[model]
    except KeyError:
        raise RuntimeError(
            f"No price for model {model!r}. Look it up on "
            f"https://orcarouter.ai/models/{model} and add it to MODEL_PRICES in "
            "invoice_injection/config.py.") from None
