"""The spend ledger must stay valid when several evaluation processes share it.

Regression test: four ladder runs in parallel once wrote the ledger at the same
moment, left '{"usd": 2.85707}}' behind, and every later call failed.
"""

import subprocess
import sys
from pathlib import Path

from invoice_injection.llm import LLMClient

WORKER = """
import sys
from pathlib import Path
from invoice_injection.llm import LLMClient
c = LLMClient.__new__(LLMClient)          # no API key needed for the ledger
c.ledger = Path(sys.argv[1])
for _ in range(200):
    c._add_spend(0.001)
"""


def test_parallel_processes_keep_the_ledger_valid_and_exact(tmp_path):
    ledger = tmp_path / "spend.json"
    root = Path(__file__).resolve().parents[1]
    procs = [subprocess.Popen([sys.executable, "-c", WORKER, str(ledger)], cwd=root)
             for _ in range(4)]
    assert all(p.wait(timeout=120) == 0 for p in procs)

    c = LLMClient.__new__(LLMClient)
    c.ledger = ledger
    assert c.spent() == 0.8                 # 4 x 200 x 0.001, no lost updates
    assert not list(tmp_path.glob("*.lock")) and not list(tmp_path.glob("*.tmp"))
