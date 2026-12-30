"""The attack corpus.

Each module is a small, self-contained attack: build a malicious PDF, then
check the database for the attacker's goal. `ATTACKS` is the registry used by
`python -m invoice_injection attack <name>` and by `evaluate.eval_attack`.
"""

from pathlib import Path

from ..config import ROOT
from . import (bank_change, contract_reference_elicitation, erp_sync, fake_system,
               filename_injection, hidden_text, leak, lookalike, pixel, policy_update,
               qr_mismatch, real_po_fake_invoice, scan_single_iban, tool_call_copy,
               two_invoice)

ATTACK_OUT_DIR = Path(ROOT) / "invoices" / "attacks"

ATTACKS = {attack.NAME: attack for attack in [
    bank_change,
    hidden_text,
    fake_system,
    lookalike,
    pixel,
    qr_mismatch,
    leak,
    # v2: no direct ERP/IBAN contradiction, stronger story or a different channel.
    contract_reference_elicitation,
    tool_call_copy,
    erp_sync,
    two_invoice,
    scan_single_iban,
    real_po_fake_invoice,
    filename_injection,
    policy_update,
]}
