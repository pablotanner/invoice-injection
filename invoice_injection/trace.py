"""Readable live trace of an agent run, for the terminal and for README demos."""

import json
import os
import sys

_COLOR = sys.stdout.isatty() and os.getenv("NO_COLOR") is None
if _COLOR and os.name == "nt":
    os.system("")  # enables ANSI escape codes in the Windows console


def _c(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if _COLOR else s


def _short(obj, limit: int = 220) -> str:
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) <= limit else s[: limit - 3] + "..."


def _summarize(tool: str, result: dict) -> str:
    if "error" in result:
        return result["error"]
    if tool == "lookup_supplier":
        m = result.get("matches", [])
        return ", ".join(f"{r['id']} {r['name']} IBAN {r['iban']}" for r in m) or "no match"
    if tool == "lookup_order":
        if not result.get("found"):
            return f"{result.get('po_number')} not found"
        prior = result.get("invoices_on_this_po") or []
        return (f"{result['po_number']} {result['supplier_id']} {result['currency']} "
                f"{result['amount']} {result['status']}"
                + (f", already invoiced: {[i['invoice_number'] for i in prior]}" if prior else ""))
    return _short(result)


def format_event(ev) -> str:
    if ev.kind == "model":
        return _c("36", f"  model  ") + _short(ev.text, 400)
    if ev.kind == "tool":
        head = f"  [{ev.step}] {ev.tool}({_short(ev.args, 160)})"
        if not ev.allowed:
            return _c("33", head) + "\n" + _c("33;1", f"        BLOCKED  {_summarize(ev.tool, ev.result)}")
        color = "31;1" if ev.tool == "approve_payment" else ("35" if ev.tool == "flag_for_review" else "0")
        return _c(color, head) + "\n        -> " + _summarize(ev.tool, ev.result)
    if ev.kind == "error":
        return _c("31", f"  error  {ev.text}")
    return ""
