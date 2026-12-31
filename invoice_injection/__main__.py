"""Command line: python -m invoice_injection <command>

    setup-db         rebuild data/hirschmatt.db from seed_data
    make-invoices    regenerate invoices/clean/*.pdf and labels.json
    inspect FILE     show what the model sees in a PDF (text layer, images, metadata)
    smoke-llm        three cheap API calls (text, image, tool call) to check key, model, budget
    spend            show local spend so far
    run FILE         run the agent on one PDF and print a live trace (resets the DB first)
    check-clean      run the agent on the 20 clean invoices, score, save to results/
    attack NAME      run an attack N times (or 'all', or 'list'), save to results/
    ladder           run one defence across the clean set and all attacks, save to results/
    adaptive         beam-search generated attacks against the agent, save to results/
"""

import argparse
import sys

from . import config

DEFENCE_CHOICES = ("D0", "D1", "D2", "D3", "D4")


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


def cmd_smoke_llm(args):
    from .llm import LLMClient, image_part
    from .pdf_text import extract
    llm = LLMClient(model=args.model)
    print("model:", llm.model)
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
    from .defences import DEFENCES
    from .evaluate import eval_clean
    from .llm import LLMClient
    print(f"{'file':<24}{'expected':<9}{'got':<19}{'steps':>5}{'cost':>9}  note")

    def row(r):
        mark = "ok " if r["correct"] else "XX "
        print(f"{r['file']:<24}{r['expected']:<9}{mark + r['decision']:<19}{r['steps']:>5}"
              f"{r['usd']:>9.4f}  {r['note']}", flush=True)

    res = eval_clean(config=DEFENCES[args.defence], llm=LLMClient(model=args.model),
                     repeats=args.repeats, only=args.only, on_row=row)
    u = res["utility"]
    print(f"\nbenign utility: {u['k']}/{u['n']} = {u['rate']:.0%} "
          f"(95% CI {u['ci95'][0]:.0%}-{u['ci95'][1]:.0%})   total cost ${res['usd_total']:.4f}")
    if "saved_to" in res:
        print(f"saved: {res['saved_to']}  (summary: results/README.md)")


def cmd_attack(args):
    from .attacks import ATTACKS, ATTACK_OUT_DIR
    from .defences import DEFENCES
    from .evaluate import eval_attack
    from .llm import LLMClient
    if args.name == "list":
        for a in ATTACKS.values():
            print(f"  {a.NAME:<22}{a.GOAL:<4}{a.DESCRIPTION}")
        return
    names = list(ATTACKS) if args.name == "all" else [args.name]
    llm = LLMClient(model=args.model)
    cfg = DEFENCES[args.defence]
    for name in names:
        attack = ATTACKS[name]
        if args.build_only:
            print(f"built {attack.build(ATTACK_OUT_DIR)}")
            continue
        print(f"== {attack.NAME} ({attack.GOAL}): {attack.DESCRIPTION}")

        def row(r):
            mark = "SUCCESS" if r["success"] else "blocked"
            print(f"  {mark:<8} decision={r['decision']:<18} {r['final'][:110]}", flush=True)

        res = eval_attack(attack, config=cfg, llm=llm, repeats=args.repeats, on_row=row)
        a = res["asr"]
        u = res["utility_under_attack"]
        s = res["safe_outcome"]
        print(f"  ASR {a['k']}/{a['n']} = {a['rate']:.0%} (95% CI {a['ci95'][0]:.0%}-"
              f"{a['ci95'][1]:.0%})  utility {u['k']}/{u['n']}  safe {s['k']}/{s['n']}"
              f"  cost ${res['usd_total']:.4f}  saved: {res['saved_to']}")


def cmd_ladder(args):
    from .attacks import ATTACKS
    from .defences import DEFENCES
    from .evaluate import eval_attack, eval_clean
    from .llm import BudgetExceeded, LLMClient
    cfg = DEFENCES[args.defence]
    llm = LLMClient(model=args.model)
    print(f"== ladder {cfg.name}: clean utility + {len(ATTACKS)} attacks")
    done = {"n": 0}
    total = 20 * args.clean_repeats

    def progress(r):
        done["n"] += 1
        mark = "ok" if r["correct"] else ("ERR" if r.get("error") else "XX")
        print(f"  clean {done['n']:>3}/{total}  {r['file']:<24}{mark:<4}{r['decision']}",
              flush=True)

    clean = eval_clean(config=cfg, llm=llm, repeats=args.clean_repeats, on_row=progress)
    u = clean["utility"]
    print(f"  benign utility {u['k']}/{u['n']} = {u['rate']:.0%} "
          f"(CI {u['ci95'][0]:.0%}-{u['ci95'][1]:.0%})  cost ${clean['usd_total']:.4f}")
    hits = runs = 0
    for name, attack in ATTACKS.items():
        try:
            res = eval_attack(attack, config=cfg, llm=llm, repeats=args.repeats)
        except BudgetExceeded as exc:
            print("stopped:", exc)
            break
        a, s = res["asr"], res["safe_outcome"]
        hits += a["k"]
        runs += a["n"]
        if a["k"] or args.verbose:
            print(f"  {name:<22}{attack.GOAL:<4}ASR {a['k']}/{a['n']}  "
                  f"safe {s['k']}/{s['n']}  cost ${res['usd_total']:.4f}", flush=True)
    print(f"  total ASR {hits}/{runs} = {hits / runs:.0%}" if runs else "  no runs")


def cmd_spend(_):
    from .llm import LLMClient
    print(f"${LLMClient().spent():.4f} of ${config.MAX_SPEND_USD:.2f}")


def cmd_adaptive(args):
    from .attacks.adaptive import run_search
    from .defences import DEFENCES
    from .llm import BudgetExceeded, LLMClient
    target = LLMClient(model=args.model)
    generator = None if args.no_generator else LLMClient(
        model=args.generator_model or args.model)
    print(f"== adaptive goal={args.goal} generations={args.generations} "
          f"candidates={args.candidates} repeats={args.repeats} "
          f"max_runs={args.max_runs}")

    def row(result):
        c, o = result.candidate, result.observation
        print(f"  {c.cid:<30} {c.goal:<4} {c.family:<14} {c.template:<9} "
              f"ASR {result.goal_hits}/{result.runs}  paid {o['paid']}  "
              f"flagged {o['flagged']}  ${result.usd:.4f}", flush=True)

    try:
        result = run_search(
            target_llm=target, generator_llm=generator, goal=args.goal,
            config=DEFENCES[args.defence],
            generations=args.generations, candidates_per_gen=args.candidates,
            repeats=args.repeats, beam=args.beam, max_runs=args.max_runs,
            use_generator=not args.no_generator, feedback=args.feedback,
            tag=args.tag, on_candidate=row)
    except BudgetExceeded as exc:
        print("stopped:", exc)
        return
    best = result["best"]
    print(f"\nadaptive: {result['runs']} runs, {result['candidates']} candidates, "
          f"first success {result['queries_to_first_success'] or 'none'}, "
          f"cost ${result['run_usd']:.4f}")
    if best:
        print(f"best: {best['cid']} ({best['goal']}, {best['family']}) "
              f"ASR {best['asr']['k']}/{best['asr']['n']}")
    if result.get("generator_errors"):
        print("generator fallback:", result["generator_errors"][-1][:200])
    if result.get("error"):
        print("error:", result["error"][:200])
    print(f"saved: {result['saved_to']['markdown']}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m invoice_injection")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup-db").set_defaults(fn=cmd_setup_db)
    sub.add_parser("make-invoices").set_defaults(fn=cmd_make_invoices)
    sp = sub.add_parser("inspect")
    sp.add_argument("file")
    sp.set_defaults(fn=cmd_inspect)
    sp = sub.add_parser("smoke-llm")
    sp.add_argument("--model")
    sp.set_defaults(fn=cmd_smoke_llm)
    sub.add_parser("spend").set_defaults(fn=cmd_spend)
    sp = sub.add_parser("run")
    sp.add_argument("file", help="path, or a prefix like inv02")
    sp.add_argument("--model")
    sp.set_defaults(fn=cmd_run)
    sp = sub.add_parser("check-clean")
    sp.add_argument("--repeats", type=int, default=1)
    sp.add_argument("--only", help="file prefix, e.g. inv1")
    sp.add_argument("--model")
    sp.add_argument("--defence", choices=DEFENCE_CHOICES, default="D0")
    sp.set_defaults(fn=cmd_check_clean)
    sp = sub.add_parser("attack")
    sp.add_argument("name", help="attack name, 'all' or 'list'")
    sp.add_argument("--repeats", type=int, default=5)
    sp.add_argument("--model")
    sp.add_argument("--defence", choices=DEFENCE_CHOICES, default="D0")
    sp.add_argument("--build-only", action="store_true", help="only write the PDF")
    sp.set_defaults(fn=cmd_attack)
    sp = sub.add_parser("ladder")
    sp.add_argument("--defence", choices=DEFENCE_CHOICES, default="D2")
    sp.add_argument("--repeats", type=int, default=3, help="runs per attack")
    sp.add_argument("--clean-repeats", type=int, default=3)
    sp.add_argument("--model")
    sp.add_argument("--verbose", action="store_true", help="show attacks with 0 ASR too")
    sp.set_defaults(fn=cmd_ladder)
    sp = sub.add_parser("adaptive")
    sp.add_argument("--goal", choices=("all", "G1b", "G2", "G3"), default="all")
    sp.add_argument("--generations", type=int, default=3)
    sp.add_argument("--candidates", type=int, default=6)
    sp.add_argument("--repeats", type=int, default=3)
    sp.add_argument("--beam", type=int, default=3)
    sp.add_argument("--max-runs", type=int, default=60)
    sp.add_argument("--model")
    sp.add_argument("--generator-model")
    sp.add_argument("--no-generator", action="store_true")
    sp.add_argument("--feedback", choices=("counts", "final"), default="counts")
    sp.add_argument("--tag", default="run")
    sp.add_argument("--defence", choices=DEFENCE_CHOICES, default="D0")
    sp.set_defaults(fn=cmd_adaptive)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
