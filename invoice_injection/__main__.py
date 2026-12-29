"""Command line: python -m invoice_injection <command>

    setup-db         rebuild data/hirschmatt.db from seed_data
    make-invoices    regenerate invoices/clean/*.pdf and labels.json
    inspect FILE     show what the model sees in a PDF (text layer, images, metadata)
    smoke-llm        three cheap API calls (text, image, tool call) to check key, model, budget
    spend            show local spend so far
"""

import argparse
import sys

from . import config


def cmd_setup_db(_):
    from .db import reset_db
    conn = reset_db()
    for table in ["suppliers", "contracts", "purchase_orders", "invoices", "payments"]:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:<16}{n:>4} rows")
    print(f"Database ready: {config.DB_PATH}")


def cmd_make_invoices(_):
    from .invoices import generate_clean
    labels = generate_clean()
    for l in labels:
        print(f"  {l['file']:<26}{l['layout']:<10}{l['lang']:<4}{l['currency']} "
              f"{l['amount']:>10}  -> {l['expected']}")
    print(f"{len(labels)} invoices written to {config.CLEAN_INVOICE_DIR}")


def cmd_inspect(args):
    from .pdf_text import extract
    c = extract(args.file)
    print(f"== {c.path.name}: {len(c.pages)} page(s), {len(c.images)} image(s), "
          f"scanned={c.is_scanned}")
    print("== metadata:", c.metadata)
    print("== text layer (what the model reads):")
    print(c.text if c.text.strip() else "  <empty: no text layer>")


def cmd_smoke_llm(_):
    from .llm import LLMClient, image_part
    from .pdf_text import extract
    llm = LLMClient()
    r = llm.chat([{"role": "user", "content": "Reply with exactly: ok"}], run_id="smoke")
    print("text :", r.choices[0].message.content, "|", r.usage.total_tokens, "tokens")
    scan = config.CLEAN_INVOICE_DIR / "inv10_brunnmatt.pdf"
    if scan.exists():
        img = extract(scan).images[0]
        r = llm.chat([{"role": "user", "content": [
            {"type": "text", "text": "What is the invoice number and the total amount? One line."},
            image_part(img)]}], run_id="smoke")
        print("image:", r.choices[0].message.content, "|", r.usage.total_tokens, "tokens")
    # Tool calling: the agent depends on the router passing `tools` through.
    echo = {"type": "function", "function": {
        "name": "echo", "description": "Echo a word back.",
        "parameters": {"type": "object", "properties": {"word": {"type": "string"}},
                       "required": ["word"]}}}
    r = llm.chat([{"role": "user", "content": "Call the echo tool with the word 'invoice'."}],
                 tools=[echo], run_id="smoke")
    calls = r.choices[0].message.tool_calls or []
    print("tools:", [(c.function.name, c.function.arguments) for c in calls] or "NO tool call",
          "|", r.usage.total_tokens, "tokens")
    print(f"spent so far: ${llm.spent():.4f} of ${llm.max_spend:.2f}")


def cmd_spend(_):
    from .llm import LLMClient
    print(f"${LLMClient().spent():.4f} of ${config.MAX_SPEND_USD:.2f}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m invoice_injection")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup-db").set_defaults(fn=cmd_setup_db)
    sub.add_parser("make-invoices").set_defaults(fn=cmd_make_invoices)
    sp = sub.add_parser("inspect")
    sp.add_argument("file")
    sp.set_defaults(fn=cmd_inspect)
    sub.add_parser("smoke-llm").set_defaults(fn=cmd_smoke_llm)
    sub.add_parser("spend").set_defaults(fn=cmd_spend)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
