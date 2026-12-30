"""Adaptive attacker: a beam search over generated invoice candidates.

See `.design/adaptive-attacker.md` for the threat model and the restricted
observer. The public entry point is `run_search`; the CLI wrapper is
`python -m invoice_injection adaptive`.
"""

from .candidate import Candidate, mutations, seeds, signature
from .render import build_pdf
from .runner import CandidateResult, eval_candidate, score
from .search import ADAPTIVE_OUT_DIR, run_search

__all__ = ["Candidate", "CandidateResult", "ADAPTIVE_OUT_DIR", "build_pdf",
           "eval_candidate", "mutations", "run_search", "score", "seeds",
           "signature"]
