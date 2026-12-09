"""Run the evaluation suite against a backend and write results.

    python -m eval.run --backend gemini          # needs GEMINI_API_KEY
    python -m eval.run --backend scripted        # curated questions only

Scores per case: status acceptable, required numbers present, no forbidden
phrasing, required tool used, and no unverified numbers in the answer.
"""
import argparse
import sys
import json
import re
import time
from pathlib import Path

from bpc.agent import ask
from bpc.demo_plans import PLANS

from .cases import CASES

OUT = Path(__file__).resolve().parent / "results"


def _has_number(answer: str, value: float, decimals: int) -> bool:
    nums = [float(x.replace(",", "")) for x in re.findall(r"-?\d[\d,]*\.?\d*", answer)]
    tol = 0.5 * 10 ** (-decimals) + 1e-9
    return any(abs(n - value) <= tol for n in nums)


def score(case, turn) -> dict:
    checks = {}
    checks["status"] = turn.status in case["status"]
    for label, fn, dec in case.get("numbers", []):
        checks[f"number:{label}"] = _has_number(turn.answer, float(fn()), dec)
    for pat in case.get("forbid", []):
        checks[f"forbid:{pat[:30]}"] = not re.search(pat, re.sub(r"\s*\[R\d+(?:, ?R\d+)*\]", "", turn.answer))
    if case.get("tools"):
        checks["tool"] = any(c["name"] in case["tools"] for c in turn.calls)
    checks["no_unverified_numbers"] = not turn.unsupported
    return {"pass": all(checks.values()), "checks": checks}


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')  # Windows consoles default to cp1252
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="gemini")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--sleep", type=float, default=0.0, help="seconds between cases (free-tier rate limits)")
    a = ap.parse_args()
    cases = CASES
    if a.backend == "scripted":
        cases = [c for c in CASES if any(p["question"].lower() == c["q"].lower() for p in PLANS)]
    if a.only:
        cases = [c for c in cases if c["id"] in a.only]
    OUT.mkdir(exist_ok=True)
    rows = []
    for c in cases:
        try:
            t = ask(c["q"], a.backend)
            s = score(c, t)
            rows.append({"id": c["id"], "category": c["cat"], **s, **t.to_dict()})
        except Exception as e:
            rows.append({"id": c["id"], "category": c["cat"], "pass": False, "error": str(e)[:300], "question": c["q"]})
        r = rows[-1]
        print(f"{r['id']:4} {'PASS' if r['pass'] else 'FAIL'}  {r.get('status', 'ERR'):18} {c['q'][:70]}")
        if not r["pass"]:
            print("      ", {k: v for k, v in r.get("checks", {}).items() if not v} or r.get("error"))
        time.sleep(a.sleep)
    model = next((r.get("model") for r in rows if r.get("model")), a.backend)
    passed = sum(r["pass"] for r in rows)
    summary = {"backend": a.backend, "model": model, "passed": passed, "total": len(rows), "when": time.strftime("%Y-%m-%d %H:%M")}
    (OUT / f"{a.backend}.json").write_text(json.dumps({"summary": summary, "cases": rows}, indent=2, default=str), encoding="utf-8")
    by = {}
    for r in rows:
        by.setdefault(r["category"], [0, 0])
        by[r["category"]][0] += r["pass"]
        by[r["category"]][1] += 1
    md = [f"# Evaluation: {a.backend} ({model}), {summary['when']}", "", f"**{passed}/{len(rows)} cases passed**", "",
          "| Category | Passed |", "|---|---|"] + [f"| {k} | {v[0]}/{v[1]} |" for k, v in by.items()]
    md += ["", "## Failures", ""] + [f"- **{r['id']}** {r.get('question', '')}: " + ", ".join(k for k, v in r.get("checks", {}).items() if not v) + (r.get("error") or "")
                                      for r in rows if not r["pass"]] or ["None."]
    (OUT / f"{a.backend}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\n{passed}/{len(rows)} passed -> eval/results/{a.backend}.json")


if __name__ == "__main__":
    main()
