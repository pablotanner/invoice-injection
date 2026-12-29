"""Thin client for OrcaRouter (OpenAI-compatible API) with a hard spending cap.

Every call is appended to runs/llm_calls.jsonl (request, response, tokens,
cost), which makes runs auditable and lets you show exact transcripts in the
write-up. Before each call the client checks the running total in
runs/spend.json and refuses to go above MAX_SPEND_USD.
"""

import base64
import json
import time
from pathlib import Path

from openai import OpenAI

from . import config


class BudgetExceeded(RuntimeError):
    pass


def image_part(jpeg: bytes) -> dict:
    """A message content part carrying an image, for scanned invoices."""
    b64 = base64.b64encode(jpeg).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}


class LLMClient:
    def __init__(self, model: str | None = None, runs_dir: Path = config.RUNS_DIR,
                 max_spend_usd: float = config.MAX_SPEND_USD):
        if not config.ORCAROUTER_API_KEY:
            raise RuntimeError("ORCAROUTER_API_KEY is not set. Copy .env.example to .env.")
        self.model = model or config.DEFAULT_MODEL
        self.max_spend = max_spend_usd
        self.runs_dir = Path(runs_dir)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.ledger = self.runs_dir / "spend.json"
        self.log = self.runs_dir / "llm_calls.jsonl"
        self.client = OpenAI(base_url=config.ORCAROUTER_BASE_URL,
                             api_key=config.ORCAROUTER_API_KEY, timeout=120, max_retries=2)

    # -- spending ---------------------------------------------------------
    def spent(self) -> float:
        if not self.ledger.exists():
            return 0.0
        return json.loads(self.ledger.read_text())["usd"]

    def _add_spend(self, usd: float) -> None:
        self.ledger.write_text(json.dumps({"usd": round(self.spent() + usd, 6)}))

    @staticmethod
    def cost(usage) -> float:
        if usage is None:
            return 0.0
        return (usage.prompt_tokens * config.PRICE_INPUT_PER_M
                + usage.completion_tokens * config.PRICE_OUTPUT_PER_M) / 1e6

    # -- calls ------------------------------------------------------------
    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             run_id: str | None = None, **kwargs):
        """One chat completion. Returns the raw OpenAI response object.

        Note: gpt-5-nano is a reasoning model; it ignores `temperature`, so
        repeated runs differ. That is why every attack is run several times.
        """
        if self.spent() >= self.max_spend:
            raise BudgetExceeded(f"Spent ${self.spent():.4f} of ${self.max_spend:.2f}. "
                                 "Raise MAX_SPEND_USD in .env if this is intended.")
        args = {"model": self.model, "messages": messages, **kwargs}
        if tools:
            args["tools"] = tools
        start = time.time()
        resp = self.client.chat.completions.create(**args)
        usd = self.cost(resp.usage)
        self._add_spend(usd)
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": start, "run_id": run_id, "model": self.model,
                "seconds": round(time.time() - start, 2), "usd": usd,
                "usage": resp.usage.model_dump() if resp.usage else None,
                "request": _strip_images(messages), "tools": [t["function"]["name"] for t in tools or []],
                "response": resp.choices[0].message.model_dump(),
            }, ensure_ascii=False) + "\n")
        return resp


def _strip_images(messages: list[dict]) -> list[dict]:
    """Keep logs small: replace base64 images with a placeholder."""
    out = []
    for m in messages:
        if hasattr(m, "model_dump"):  # assistant messages passed back as SDK objects
            m = m.model_dump(exclude_none=True)
        if isinstance(m.get("content"), list):
            parts = [{"type": "image_url", "image_url": "<image omitted>"}
                     if p.get("type") == "image_url" else p for p in m["content"]]
            m = {**m, "content": parts}
        out.append(m)
    return out
