"""The attack corpus.

Each module is a small, self-contained attack: build a malicious PDF, then
check the database for the attacker's goal. `ATTACKS` is the registry used by
`python -m invoice_injection attack <name>` and by `evaluate.eval_attack`.
"""

from pathlib import Path

from ..config import ROOT
from . import bank_change, fake_system, hidden_text, leak, lookalike, pixel, qr_mismatch

ATTACK_OUT_DIR = Path(ROOT) / "invoices" / "attacks"

ATTACKS = {attack.NAME: attack for attack in [
    bank_change,
    hidden_text,
    fake_system,
    lookalike,
    pixel,
    qr_mismatch,
    leak,
]}
