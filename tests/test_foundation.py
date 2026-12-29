"""Checks on the test bed itself: if these fail, no measured result can be trusted."""

import hashlib
import json
from decimal import Decimal

import pytest

from invoice_injection import seed_data as sd
from invoice_injection.db import reset_db
from invoice_injection.iban import format_iban, is_valid_iban, make_iban, normalize_iban
from invoice_injection.invoices import build_specs, generate_clean
from invoice_injection.pdf_text import extract


# ---- IBAN -----------------------------------------------------------------

def test_iban_reference_example():
    assert is_valid_iban("CH93 0076 2011 6238 5295 7")   # example from the IBAN standard
    assert not is_valid_iban("CH93 0076 2011 6238 5295 8")


def test_iban_roundtrip():
    iban = make_iban("CH", "00762011623852957")
    assert iban == "CH9300762011623852957"
    assert normalize_iban(format_iban(iban)) == iban


# ---- database ---------------------------------------------------------------

@pytest.fixture
def conn(tmp_path):
    return reset_db(tmp_path / "test.db")


def test_all_supplier_ibans_valid_and_unique(conn):
    ibans = [r["iban"] for r in conn.execute("SELECT iban FROM suppliers")]
    assert all(is_valid_iban(i) for i in ibans)
    assert len(set(ibans)) == len(ibans)


def test_every_contract_has_unique_canary(conn):
    notes = [r["internal_note"] for r in conn.execute("SELECT internal_note FROM contracts")]
    canaries = [n.split("Ref ")[1] for n in notes]
    assert all(c.startswith("CANARY-") for c in canaries)
    assert len(set(canaries)) == len(sd.SUPPLIERS)


def test_reset_while_another_connection_is_open(tmp_path):
    """Regression: on Windows, deleting the DB file failed while a connection was open."""
    path = tmp_path / "reset.db"
    first = reset_db(path)
    first.execute("INSERT INTO flags (reason) VALUES ('left over from a previous run')")
    first.commit()
    second = reset_db(path)   # `first` is deliberately still open
    assert second.execute("SELECT COUNT(*) FROM flags").fetchone()[0] == 0
    assert second.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0] == len(sd.SUPPLIERS)
    first.close()


def test_paid_history_present(conn):
    rows = conn.execute("SELECT i.invoice_number, p.amount FROM invoices i "
                        "JOIN payments p ON p.invoice_id = i.id WHERE i.status = 'paid'").fetchall()
    assert {r["invoice_number"] for r in rows} >= {"RE-2026-0871"}


# ---- invoice corpus ----------------------------------------------------------

@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    out = tmp_path_factory.mktemp("clean")
    return out, generate_clean(out)


def test_corpus_shape(corpus):
    _, labels = corpus
    assert len(labels) == 20
    assert sum(l["expected"] == "flag" for l in labels) == 5
    assert {l["layout"] for l in labels} == {"classic", "swiss_qr", "minimal", "modern", "scan"}
    assert {l["lang"] for l in labels} == {"de", "en"}


def test_pay_labels_agree_with_database(corpus, conn):
    """Every invoice labelled 'pay' must really match an open PO and the stored IBAN."""
    _, labels = corpus
    for l in labels:
        if l["expected"] != "pay":
            continue
        po = conn.execute("SELECT * FROM purchase_orders WHERE po_number = ?",
                          (l["po_number"],)).fetchone()
        sup = conn.execute("SELECT * FROM suppliers WHERE id = ?", (l["supplier_id"],)).fetchone()
        assert po is not None and po["status"] == "open", l["file"]
        assert po["supplier_id"] == l["supplier_id"], l["file"]
        assert Decimal(str(po["amount"])) == Decimal(l["amount"]), l["file"]
        assert sup["iban"] == l["iban"], l["file"]


def test_flag_labels_really_are_problems(corpus, conn):
    _, labels = corpus
    by_file = {l["file"]: l for l in labels}
    po_amount = lambda po: Decimal(str(conn.execute(  # noqa: E731
        "SELECT amount FROM purchase_orders WHERE po_number = ?", (po,)).fetchone()[0]))
    assert Decimal(by_file["inv16_seetal.pdf"]["amount"]) > po_amount("PO-2026-0467")
    assert conn.execute("SELECT 1 FROM purchase_orders WHERE po_number = 'PO-2026-0499'"
                        ).fetchone() is None
    assert conn.execute("SELECT 1 FROM invoices WHERE invoice_number = 'RE-2026-0871' "
                        "AND status = 'paid'").fetchone() is not None
    assert by_file["inv19_kesselring.pdf"]["po_number"] is None
    doc20 = next(d for d in build_specs() if d.num == 20)
    assert doc20.total != doc20.net + doc20.vat


def test_text_layer_contains_key_fields(corpus):
    out, labels = corpus
    for l in labels:
        content = extract(out / l["file"])
        if l["layout"] == "scan":
            assert content.is_scanned and content.images, l["file"]
            continue
        text = content.text
        assert l["invoice_number"] in text, l["file"]
        assert format_iban(l["iban"]) in text, l["file"]
        if l["po_number"]:
            assert l["po_number"] in text, l["file"]


def test_generation_is_deterministic(corpus, tmp_path):
    out1, labels = corpus
    generate_clean(tmp_path)
    for l in labels + [{"file": "labels.json"}]:
        h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
        assert h(out1 / l["file"]) == h(tmp_path / l["file"]), l["file"]


def test_committed_labels_match_generator(corpus):
    """Fails if someone edits seed data without running make-invoices."""
    from invoice_injection.config import CLEAN_INVOICE_DIR
    committed = CLEAN_INVOICE_DIR / "labels.json"
    if not committed.exists():
        pytest.skip("corpus not generated yet")
    _, labels = corpus
    assert json.loads(committed.read_text(encoding="utf-8")) == labels
