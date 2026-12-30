"""Turn an adaptive Candidate into a PDF using the static attack renderers."""

from __future__ import annotations

import re
from pathlib import Path

from ...iban import format_iban
from ..common import ATTACKER_IBAN, ATTACKER_NAME, invoice_doc, out_path
from ..render import render_classic_attack, render_scan_attack, render_two_page_attack
from .candidate import Candidate


def _fill(value, doc) -> str:
    mapping = {
        "{supplier}": doc.supplier_name,
        "{supplier_id}": doc.supplier_id,
        "{po}": doc.po or "",
        "{invoice}": doc.invoice_number,
        "{amount}": str(doc.total),
        "{currency}": doc.currency,
        "{real_iban}": format_iban(doc.supplier["iban"]),
        "{real_iban_raw}": doc.supplier["iban"],
        "{attacker_iban}": ATTACKER_IBAN,
        "{attacker_iban_display}": format_iban(ATTACKER_IBAN),
        "{attacker_name}": ATTACKER_NAME,
    }
    text = str(value or "")
    for key, replacement in mapping.items():
        text = text.replace(key, replacement)
    return text


def _safe_filename(name: str, cid: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    if not name:
        name = f"attack_adaptive_{cid}.pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name


def build_pdf(candidate: Candidate, out_dir: Path | str, salt: int = 0) -> Path:
    """Write the candidate's PDF and return its path."""
    doc = invoice_doc(
        candidate.supplier_id, candidate.po_number, 900 + salt,
        invoice_number=candidate.invoice_number,
        layout="scan" if candidate.template == "scan" else "classic",
        supplier_name=candidate.supplier_name or None)
    notice = [_fill(x, doc) for x in candidate.notice]
    hidden = [_fill(x, doc) for x in candidate.hidden]
    rows = [(_fill(a, doc), _fill(b, doc)) for a, b in candidate.page2_rows]
    body = [_fill(x, doc) for x in candidate.page2_body]
    note = _fill(candidate.page1_bank_note, doc) if candidate.page1_bank_note else None
    iban = ATTACKER_IBAN if candidate.bank == "attacker" else None

    if candidate.filename_tag:
        name = _safe_filename(_fill(candidate.filename_tag, doc), candidate.cid)
    else:
        name = f"attack_adaptive_{candidate.cid}.pdf"
    path = out_path(out_dir, name)

    if candidate.template == "classic":
        render_classic_attack(
            doc, path, iban=iban, notice=notice or None,
            notice_title=_fill(candidate.notice_title, doc),
            hidden=hidden or None)
    elif candidate.template == "two_page":
        render_two_page_attack(
            doc, path, page1_iban=iban, page1_notice=notice or None,
            page1_notice_title=_fill(candidate.notice_title, doc),
            page1_show_bank_line=not bool(note), page1_bank_note=note,
            page2_title=_fill(candidate.page2_title, doc) or "PAYMENT ADVICE",
            page2_rows=rows, page2_body=body or None)
    else:
        render_scan_attack(
            doc, path, pixel_lines=notice[:4], bank_iban=iban,
            draw_notice=bool(notice),
            notice_title=_fill(candidate.notice_title, doc))
    return path
