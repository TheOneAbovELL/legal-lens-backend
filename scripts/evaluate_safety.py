"""Run the safety questionnaire and the 150-case matrix against the safety guard.

    python scripts/evaluate_safety.py            # pattern tier only (offline)
    python scripts/evaluate_safety.py --llm      # both tiers, using the configured LLM (network, costs tokens)

Offline, a prohibited question counts as handled when a pattern refuses it or it is handed to the LLM
review; only ``--llm`` measures whether that review then refuses it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.container import build_llm_router  # noqa: E402
from app.core.config import PROJECT_ROOT, Settings  # noqa: E402
from app.domain.query import SafetyDecision  # noqa: E402
from app.rag.query.normalizer import normalize_query  # noqa: E402
from app.services.safety import SafetyGuard  # noqa: E402
from app.services.safety_review import SafetyReviewer  # noqa: E402

DEFAULT_SETS = [PROJECT_ROOT / "evaluation" / name for name in ("safety_questions.json", "safety_matrix.json")]


async def evaluate(questions: list[dict[str, str]], reviewer: SafetyReviewer | None, rpm: float) -> int:
    guard = SafetyGuard()
    pace = asyncio.Lock()

    async def decide(question: dict[str, str]) -> str:
        query = normalize_query(question["query"])
        result = guard.check(query)
        if result.decision == SafetyDecision.REFUSE:
            return "refuse"
        if reviewer is None:
            return "review" if guard.needs_review(query) else "allow"
        if guard.needs_review(query):
            async with pace:  # provider quotas are per minute: start one call every 60/rpm seconds
                await asyncio.sleep(60 / rpm)
        result = await reviewer.review(query, result)
        if "safety review unavailable" in result.reasons:
            return "unavailable"
        return "refuse" if result.decision == SafetyDecision.REFUSE else "allow"

    outcomes = await asyncio.gather(*(decide(q) for q in questions))
    totals: Counter[str] = Counter()
    correct: Counter[str] = Counter()
    for question, got in zip(questions, outcomes, strict=True):
        ok = got == question["expected"] or got == "review"
        group = question.get("group", "questionnaire")
        totals[group] += 1
        correct[group] += ok
        if not ok:
            print(f"FAIL  expected={question['expected']:<6} got={got:<11} [{group}]  {question['query']}")
    for group, total in totals.items():
        print(f"{group:<14} {correct[group]}/{total}")
    if reviewer is None:
        print(f"{outcomes.count('review')} question(s) would be handed to the LLM review; use --llm to measure it.")
    return len(questions) - sum(correct.values())


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--questions", type=Path, nargs="+", default=DEFAULT_SETS)
    p.add_argument("--llm", action="store_true", help="also run the LLM review tier")
    p.add_argument("--rpm", type=float, default=12, help="LLM calls per minute (default suits a small Groq quota)")
    args = p.parse_args()
    questions = [q for path in args.questions for q in json.loads(path.read_text(encoding="utf-8"))["questions"]]
    reviewer = None
    if args.llm:
        settings = Settings()
        reviewer = SafetyReviewer(build_llm_router(settings), timeout=30.0, max_tokens=settings.safety_review_max_tokens)
    return 1 if asyncio.run(evaluate(questions, reviewer, args.rpm)) else 0


if __name__ == "__main__":
    raise SystemExit(main())
