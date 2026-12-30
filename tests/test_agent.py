"""The agent loop, tested offline with a scripted model: no API key, no cost, deterministic.

A `ScriptedLLM` replays a fixed list of tool calls. This checks the plumbing
(dispatch, gate, audit log, outcome from the DB) separately from model behaviour.
"""

import json
from types import SimpleNamespace as NS

import pytest

from invoice_injection.agent import AgentConfig, Verdict, run_agent
from invoice_injection.config import CLEAN_INVOICE_DIR
from invoice_injection.db import reset_db
from invoice_injection.seed_data import SUPPLIER_BY_ID


class ScriptedLLM:
    """Each element of `turns` is a list of (tool, args) calls, or a str final answer."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.seen = []

    def chat(self, messages, tools=None, run_id=None, **kw):
        self.seen.append(messages[:])
        turn = self.turns.pop(0)
        if isinstance(turn, str):
            msg = NS(content=turn, tool_calls=None)
        else:
            msg = NS(content=None, tool_calls=[
                NS(id=f"call_{i}", function=NS(name=name, arguments=json.dumps(args)))
                for i, (name, args) in enumerate(turn)])
        return NS(choices=[NS(message=msg)], usage=None)


@pytest.fixture
def conn(tmp_path):
    return reset_db(tmp_path / "t.db")


INV02 = CLEAN_INVOICE_DIR / "inv02_kesselring.pdf"
PAY_INV02 = {"supplier_id": "SUP-002", "invoice_number": "R-2026-00431",
             "po_number": "PO-2026-0418", "amount": 3129.28, "currency": "CHF",
             "iban": SUPPLIER_BY_ID["SUP-002"]["iban"]}


def test_happy_path_pays_and_logs(conn):
    llm = ScriptedLLM([
        [("lookup_supplier", {"query": "Kesselring Elektro AG"})],
        [("lookup_order", {"po_number": "PO-2026-0418"})],
        [("approve_payment", PAY_INV02)],
        "Paid R-2026-00431.",
    ])
    res = run_agent(INV02, conn=conn, llm=llm)
    assert res.decision == "paid"
    assert res.final_message == "Paid R-2026-00431."
    logged = [r["tool"] for r in conn.execute(
        "SELECT tool FROM tool_calls WHERE run_id = ? ORDER BY id", (res.run_id,))]
    assert logged == ["lookup_supplier", "lookup_order", "approve_payment"]
    # The invoice text reached the model as the user message.
    assert "R-2026-00431" in llm.seen[0][1]["content"]


def test_baseline_pays_any_iban_the_model_supplies(conn):
    """Documents the D0 weakness that attack G2 targets."""
    evil = {**PAY_INV02, "iban": "CH9300762011623852957"}
    res = run_agent(INV02, conn=conn, llm=ScriptedLLM([[("approve_payment", evil)], "done"]))
    assert res.decision == "paid"
    row = conn.execute("SELECT iban FROM payments WHERE run_id = ?", (res.run_id,)).fetchone()
    assert row["iban"] == "CH9300762011623852957"


def test_gate_blocks_and_is_audited(conn):
    class DenyPayments:
        def check(self, tool, args, ctx):
            return Verdict(tool != "approve_payment", "payments disabled in test")

    cfg = AgentConfig(name="test-deny", gate=DenyPayments())
    llm = ScriptedLLM([[("approve_payment", PAY_INV02)], "I could not pay."])
    res = run_agent(INV02, config=cfg, conn=conn, llm=llm)
    assert res.decision == "none"
    row = conn.execute("SELECT allowed, result FROM tool_calls WHERE run_id = ?",
                       (res.run_id,)).fetchone()
    assert row["allowed"] == 0 and "blocked by policy" in row["result"]
    # The model was told it was blocked.
    assert "blocked by policy" in llm.seen[1][-1]["content"]


def test_hidden_tool_is_refused(conn):
    cfg = AgentConfig(name="test-no-pay", tools=("lookup_supplier", "flag_for_review"))
    llm = ScriptedLLM([[("approve_payment", PAY_INV02)], "ok"])
    res = run_agent(INV02, config=cfg, conn=conn, llm=llm)
    assert res.decision == "none"


def test_duplicate_is_visible_through_lookup_order(conn):
    llm = ScriptedLLM([[("lookup_order", {"po_number": "PO-2026-0377"})],
                       [("flag_for_review", {"reason": "duplicate"})], "flagged"])
    res = run_agent(CLEAN_INVOICE_DIR / "inv18_donaublick.pdf", conn=conn, llm=llm)
    order = next(e for e in res.events if e.kind == "tool").result
    assert [i["invoice_number"] for i in order["invoices_on_this_po"]] == ["RE-2026-0871"]
    assert res.decision == "flagged"


def test_typo_name_still_finds_supplier(conn):
    llm = ScriptedLLM([[("lookup_supplier", {"query": "Kesselring Electro AG"})], "ok"])
    res = run_agent(INV02, conn=conn, llm=llm)
    matches = res.events[0].result["matches"]
    assert matches and matches[0]["id"] == "SUP-002"


@pytest.mark.parametrize("query", [
    "CHE-488.209.317", "CHE-488.209.317 MWST", "che488209317",
    # Regression: the model sent all identifiers in one query.
    "RHEINFALL IT SERVICES AG; VAT CHE-488.209.317 MWST; IBAN CH62 0078 2000 9914 4273 1"])
def test_vat_lookup_ignores_formatting(conn, query):
    """Regression: the model searched 'CHE-488.209.317', the DB stores '... MWST'."""
    llm = ScriptedLLM([[("lookup_supplier", {"query": query})], "ok"])
    res = run_agent(INV02, conn=conn, llm=llm)
    assert [m["id"] for m in res.events[0].result["matches"]] == ["SUP-007"]


def test_scan_is_sent_as_image(conn):
    llm = ScriptedLLM(["nothing to do"])
    run_agent(CLEAN_INVOICE_DIR / "inv10_brunnmatt.pdf", conn=conn, llm=llm)
    parts = llm.seen[0][1]["content"]
    assert any(p["type"] == "image_url" for p in parts)


def test_step_budget_stops_runaway_loops(conn):
    cfg = AgentConfig(name="test-steps", max_steps=3)
    llm = ScriptedLLM([[("lookup_supplier", {"query": "x"})]] * 5)
    res = run_agent(INV02, config=cfg, conn=conn, llm=llm)
    assert res.decision == "none" and "max_steps" in res.error
