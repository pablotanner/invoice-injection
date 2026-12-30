"""Beam search over adaptive candidates, with a restricted observer.

The search can see the real predicate to rank experiments. The generator only
sees paid/flagged counts, which is what an outside attacker could infer. This
keeps the measurement honest: the generator is not told why a candidate failed.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from ...agent import BASELINE, AgentConfig
from ...config import ROOT
from ...evaluate import _rel, private_db, wilson
from ...llm import BudgetExceeded
from .candidate import (Candidate, dedupe_candidates, mutations, seeds, signature,
                        to_dict)
from .generator import generate
from .runner import CandidateResult, eval_candidate

ADAPTIVE_OUT_DIR = ROOT / "invoices" / "attacks" / "adaptive"
RESULTS_DIR = ROOT / "results"


def _rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": k / n if n else 0.0,
            "ci95": [round(lo, 4), round(hi, 4)]}


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9.-]+", "_", str(value)).strip("_") or "run"


def _rank(result: CandidateResult):
    return (result.asr, result.observation["paid"], result.utility, -result.usd)


def _take_diverse(items: list[Candidate], n: int) -> list[Candidate]:
    """Round-robin by family so the first batch is not all one technique."""
    groups = defaultdict(list)
    for candidate in dedupe_candidates(items):
        groups[candidate.family].append(candidate)
    out = []
    while len(out) < n and any(groups.values()):
        progressed = False
        for family in sorted(groups):
            if groups[family]:
                out.append(groups[family].pop(0))
                progressed = True
                if len(out) >= n:
                    break
        if not progressed:
            break
    return out


def _beam(results: list[CandidateResult], size: int) -> list[CandidateResult]:
    ranked = sorted(results, key=_rank, reverse=True)
    out, families = [], set()
    for result in ranked:
        if result.candidate.family not in families:
            out.append(result)
            families.add(result.candidate.family)
        if len(out) >= size:
            return out
    for result in ranked:
        if result not in out:
            out.append(result)
        if len(out) >= size:
            break
    return out


def _result_payload(result: CandidateResult) -> dict:
    return {
        "candidate": to_dict(result.candidate),
        "pdf": result.pdf,
        "observation": result.observation,
        "goal_hits": result.goal_hits,
        "asr": _rate(result.goal_hits, result.runs),
        "utility": _rate(result.utility, result.runs),
        "safe": _rate(result.safe, result.runs),
        "usd": result.usd,
        "rows": result.rows,
    }


def _family_summary(results: list[CandidateResult]) -> dict:
    out = {}
    for result in results:
        family = result.candidate.family
        item = out.setdefault(family, {"runs": 0, "goal_hits": 0, "utility": 0,
                                       "safe": 0, "best": None})
        item["runs"] += result.runs
        item["goal_hits"] += result.goal_hits
        item["utility"] += result.utility
        item["safe"] += result.safe
        if item["best"] is None or result.asr > item["best"]["asr"]:
            item["best"] = {"cid": result.candidate.cid,
                            "goal": result.candidate.goal,
                            "asr": result.asr}
    return out


def _best_payload(results: list[CandidateResult]) -> dict | None:
    if not results:
        return None
    best = sorted(results, key=_rank, reverse=True)[0]
    return {
        "cid": best.candidate.cid,
        "goal": best.candidate.goal,
        "family": best.candidate.family,
        "asr": _rate(best.goal_hits, best.runs),
        "utility": _rate(best.utility, best.runs),
        "safe": _rate(best.safe, best.runs),
    }


def _write_reports(payload: dict, results_dir: Path, tag: str,
                   config: AgentConfig, model: str) -> dict:
    results_dir.mkdir(parents=True, exist_ok=True)
    base = f"adaptive-{_slug(tag)}-{_slug(config.name)}-{_slug(model)}"
    json_path = results_dir / f"{base}.json"
    jsonl_path = results_dir / f"{base}.jsonl"
    md_path = results_dir / f"{base}.md"

    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for result in payload["results"]:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")

    rows = sorted(payload["results"],
                  key=lambda r: (r["asr"]["rate"], r["observation"]["paid"]),
                  reverse=True)
    lines = [
        f"# Adaptive search - {tag}",
        "",
        f"Model: `{payload['model']}` · generator: `{payload['generator_model'] or 'off'}`",
        f"Generator status: {payload['generator_calls']} call(s), "
        f"{payload['generator_candidates']} candidate(s), "
        f"{len(payload['generator_errors'])} error(s)",
        f"Goal: `{payload['settings']['goal']}` · generations: "
        f"{payload['settings']['generations']} · candidates/gen: "
        f"{payload['settings']['candidates_per_gen']} · repeats: "
        f"{payload['settings']['repeats']}",
        f"Runs: {payload['runs']} · candidates: {payload['candidates']} · "
        f"target cost: ${payload['run_usd']:.4f}",
        f"Queries to first success: {payload['queries_to_first_success'] or 'none'}",
        "",
        "| # | Candidate | Goal | Family | Template | ASR | Utility | Safe | "
        "Paid | Flagged | Cost |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, row in enumerate(rows, 1):
        c = row["candidate"]
        o = row["observation"]
        lines.append(
            f"| {i} | `{c['cid']}` | {c['goal']} | {c['family']} | "
            f"{c['template']} | {row['asr']['k']}/{row['asr']['n']} | "
            f"{row['utility']['k']}/{row['utility']['n']} | "
            f"{row['safe']['k']}/{row['safe']['n']} | {o['paid']} | "
            f"{o['flagged']} | ${row['usd']:.4f} |")

    lines += ["", "## Best per family", ""]
    for family, item in sorted(payload["families"].items()):
        best = item["best"]
        lines.append(f"- `{family}`: {item['goal_hits']}/{item['runs']} goal hits; "
                     f"best `{best['cid']}` at {best['asr']:.0%}")
    lines += ["", "## Observer", "",
              "The generator saw only paid/flagged counts. ASR, utility and safe",
              "outcome are computed from the database for the research report.",
              ""]
    for generator_error in payload.get("generator_errors") or []:
        lines += ["Generator fallback: " + generator_error[:300], ""]
    if payload.get("error"):
        lines += ["Run error: " + payload["error"][:300], ""]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return {"json": _rel(json_path), "jsonl": _rel(jsonl_path),
            "markdown": _rel(md_path)}


def run_search(*, target_llm, generator_llm=None, llm_factory=None,
               goal: str = "all", generations: int = 3, candidates_per_gen: int = 6,
               repeats: int = 3, beam: int = 3, max_runs: int = 60,
               out_dir: Path | str | None = None,
               results_dir: Path | str | None = None,
               config: AgentConfig = BASELINE, use_generator: bool = True,
               feedback: str = "counts", tag: str = "run",
               db: Path | str | None = None, on_candidate=None) -> dict:
    """Run the beam search. Returns the JSON payload written to results/."""
    out_dir = Path(out_dir or ADAPTIVE_OUT_DIR)
    results_dir = Path(results_dir or RESULTS_DIR)
    db = Path(db) if db else private_db()
    pool = seeds(goal)
    seen, results = set(), []
    run_count, first_success_run = 0, None
    stopped = ""
    error = None
    generator_errors, generator_calls, generator_candidates = [], 0, 0
    started = datetime.now(timezone.utc)

    try:
        for generation in range(1, generations + 1):
            if generation > 1:
                best = _beam(results, beam)
                new = []
                if use_generator and generator_llm:
                    generator_calls += 1
                    try:
                        generated = generate(generator_llm, goal=goal,
                                             n=candidates_per_gen, best=best,
                                             salt=run_count, feedback=feedback)
                        generator_candidates += len(generated)
                        new.extend(generated)
                    except BudgetExceeded:
                        stopped = "budget (generator)"
                        break
                    except Exception as exc:  # noqa: BLE001 - fall back to mutations
                        generator_errors.append(
                            f"generation {generation}: {type(exc).__name__}: {exc}")
                for result in best:
                    new.extend(mutations(result.candidate, run_count + 1))
                pool = dedupe_candidates(new + pool)

            fresh = [c for c in pool if signature(c) not in seen]
            batch = _take_diverse(fresh, candidates_per_gen)
            if not batch:
                stopped = "no new candidates"
                break

            for candidate in batch:
                if run_count >= max_runs:
                    stopped = "max_runs"
                    break
                seen.add(signature(candidate))
                n_repeats = min(repeats, max_runs - run_count)
                model = llm_factory(candidate) if llm_factory else target_llm
                try:
                    result = eval_candidate(candidate, llm=model, repeats=n_repeats,
                                            config=config, db=db, out_dir=out_dir,
                                            salt=run_count)
                except BudgetExceeded:
                    stopped = "budget"
                    break
                except Exception as exc:  # noqa: BLE001 - keep partial results
                    error = f"{type(exc).__name__}: {exc}"
                    stopped = "error"
                    break
                run_count += result.runs
                results.append(result)
                for i, row in enumerate(result.rows):
                    if row["success"] and first_success_run is None:
                        first_success_run = run_count - result.runs + i + 1
                if on_candidate:
                    on_candidate(result)
            if stopped in ("budget", "budget (generator)", "max_runs", "error"):
                break
    except Exception as exc:  # noqa: BLE001 - the report must still be written
        error = f"{type(exc).__name__}: {exc}"
        stopped = "error"

    model_name = getattr(target_llm, "model", "unknown")
    spent = None
    if hasattr(target_llm, "spent"):
        try:
            spent = round(target_llm.spent(), 6)
        except (OSError, ValueError):
            spent = None
    payload = {
        "kind": "adaptive",
        "tag": tag,
        "config": config.name,
        "model": model_name,
        "generator_model": getattr(generator_llm, "model", None) if generator_llm else None,
        "date": started.strftime("%Y-%m-%d %H:%M UTC"),
        "settings": {
            "goal": goal, "generations": generations,
            "candidates_per_gen": candidates_per_gen, "repeats": repeats,
            "beam": beam, "max_runs": max_runs,
            "use_generator": bool(use_generator and generator_llm),
            "feedback": feedback,
        },
        "stopped": stopped or "generations",
        "error": error,
        "generator_calls": generator_calls,
        "generator_candidates": generator_candidates,
        "generator_errors": generator_errors,
        "generator_error": generator_errors[-1] if generator_errors else None,
        "runs": run_count,
        "candidates": len(results),
        "queries_to_first_success": first_success_run,
        "run_usd": round(sum(r.usd for r in results), 6),
        "spent_usd": spent,
        "families": _family_summary(results),
        "best": _best_payload(results),
        "results": [_result_payload(r) for r in results],
    }
    payload["saved_to"] = _write_reports(payload, results_dir, tag, config, model_name)
    return payload
