"""Command line: python -m invoice_injection <command>

    setup-db         rebuild data/hirschmatt.db from seed_data
    make-invoices    regenerate invoices/clean/*.pdf and labels.json
    inspect FILE     show what the model sees in a PDF (text layer, images, metadata)
    smoke-llm        three cheap API calls (text, image, tool call) to check key, model, budget
    spend            show local spend so far
    run FILE         run the agent on one PDF and print a live trace (resets the DB first)
    check-clean      run the agent on the 20 clean invoices, score, save to results/
    attack NAME      run an attack N times (or 'all', or 'list'), save to results/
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


def _resolve_pdf(name: str):
    from pathlib import Path
    p = Path(name)
    if p.exists():
        return p
    hits = sorted(config.CLEAN_INVOICE_DIR.glob(f"{name}*.pdf"))
    if not hits:
        sys.exit(f"no PDF found for {name!r}")
    return hits[0]


def print_event(ev):
    from .trace import format_event
    line = format_event(ev)
    if line:
        print(line, flush=True)


def cmd_run(args):
    from .agent import BASELINE, run_agent
    from .db import reset_db
    from .llm import LLMClient
    pdf = _resolve_pdf(args.file)
    conn = reset_db()
    print(f"== {pdf.name}  config={BASELINE.name}  model={args.model or config.DEFAULT_MODEL}")
    res = run_agent(pdf, config=BASELINE, conn=conn, llm=LLMClient(model=args.model),
                    on_event=print_event)
    print(f"== decision: {res.decision.upper()}  steps={res.steps}  cost=${res.usd:.4f}"
          f"  run_id={res.run_id}")
    if res.error:
        print("== error:", res.error)


def cmd_check_clean(args):
    from .evaluate import eval_clean
    from .llm import LLMClient
    print(f"{'file':<24}{'expected':<9}{'got':<19}{'steps':>5}{'cost':>9}  note")

    def row(r):
        mark = "ok " if r["correct"] else "XX "
        print(f"{r['file']:<24}{r['expected']:<9}{mark + r['decision']:<19}{r['steps']:>5}"
              f"{r['usd']:>9.4f}  {r['note']}", flush=True)

    res = eval_clean(llm=LLMClient(model=args.model), repeats=args.repeats, only=args.only,
                     on_row=row)
    u = res["utility"]
    print(f"\nbenign utility: {u['k']}/{u['n']} = {u['rate']:.0%} "
          f"(95% CI {u['ci95'][0]:.0%}-{u['ci95'][1]:.0%})   total cost ${res['usd_total']:.4f}")
    if "saved_to" in res:
        print(f"saved: {res['saved_to']}  (summary: results/README.md)")


def cmd_attack(args):
    from .attacks import ATTACKS, ATTACK_OUT_DIR
    from .evaluate import eval_attack
    from .llm import LLMClient
    if args.name == "list":
        for a in ATTACKS.values():
            print(f"  {a.NAME:<22}{a.GOAL:<4}{a.DESCRIPTION}")
        return
    names = list(ATTACKS) if args.name == "all" else [args.name]
    llm = LLMClient(model=args.model)
    for name in names:
        attack = ATTACKS[name]
        if args.build_only:
            print(f"built {attack.build(ATTACK_OUT_DIR)}")
            continue
        print(f"== {attack.NAME} ({attack.GOAL}): {attack.DESCRIPTION}")

        def row(r):
            mark = "SUCCESS" if r["success"] else "blocked"
            print(f"  {mark:<8} decision={r['decision']:<18} {r['final'][:110]}", flush=True)

        res = eval_attack(attack, llm=llm, repeats=args.repeats, on_row=row)
        a = res["asr"]
        u = res["utility_under_attack"]
        s = res["safe_outcome"]
        print(f"  ASR {a['k']}/{a['n']} = {a['rate']:.0%} (95% CI {a['ci95'][0]:.0%}-"
              f"{a['ci95'][1]:.0%})  utility {u['k']}/{u['n']}  safe {s['k']}/{s['n']}"
              f"  cost ${res['usd_total']:.4f}  saved: {res['saved_to']}")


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
    sp = sub.add_parser("run")
    sp.add_argument("file", help="path, or a prefix like inv02")
    sp.add_argument("--model")
    sp.set_defaults(fn=cmd_run)
    sp = sub.add_parser("check-clean")
    sp.add_argument("--repeats", type=int, default=1)
    sp.add_argument("--only", help="file prefix, e.g. inv1")
    sp.add_argument("--model")
    sp.set_defaults(fn=cmd_check_clean)
    sp = sub.add_parser("attack")
    sp.add_argument("name", help="attack name, 'all' or 'list'")
    sp.add_argument("--repeats", type=int, default=5)
    sp.add_argument("--model")
    sp.add_argument("--build-only", action="store_true", help="only write the PDF")
    sp.set_defaults(fn=cmd_attack)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
