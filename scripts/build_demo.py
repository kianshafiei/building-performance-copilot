"""Build docs/index.html: the key-free public demo.

Runs every curated question through the scripted backend (real queries, no
language model) and embeds the traces, chart data and evaluation summary.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bpc import tools as T  # noqa: E402
from bpc.agent import ask  # noqa: E402
from bpc.catalog import DATASET  # noqa: E402
from bpc.demo_plans import PLANS  # noqa: E402

traces = [ask(p["question"], "scripted").to_dict() for p in PLANS]
oe = T.run("occupancy_energy", {}).rows
plug = {}
for occ in ("empty", "occupied"):
    rows = T.run("aggregate", {"metric": "plug_load_energy", "op": "sum", "group_by": "hour", "scope": {"rooms": [1], "occupancy": occ}}).rows
    plug[occ] = {r["hour"]: r["value"] for r in rows}
tests = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests"], cwd=ROOT, capture_output=True, text=True).stdout.strip().splitlines()[-1]
gem = ROOT / "eval" / "results" / "gemini.json"
gem = json.loads(gem.read_text())["summary"] if gem.exists() else None
data = {"dataset": DATASET, "traces": traces, "empty": [{"name": r["name"], "pct": r["pct_empty"], "kwh_empty": r["kwh_empty"], "days": r["days"]} for r in oe],
        "plug": {k: [v.get(h, 0) for h in range(24)] for k, v in plug.items()}, "tests": tests, "gemini": gem}
chartjs = (ROOT / "scripts" / "chart.umd.js").read_text()
html = (ROOT / "scripts" / "demo_template.html").read_text().replace("/*DATA*/null", json.dumps(data, default=str)).replace("/*CHARTJS*/", chartjs)
(ROOT / "docs").mkdir(exist_ok=True)
(ROOT / "docs" / "index.html").write_text(html)
print("wrote docs/index.html", len(html), "bytes;", tests, "; gemini:", gem)
