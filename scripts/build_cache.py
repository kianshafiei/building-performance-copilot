"""Compute the hosted demo cache from the real, checked-in ROBOD CSV files."""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bpc.agent import _clean, ask  # noqa: E402
from bpc.demo_plans import PLANS  # noqa: E402


def main():
    cache = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "ROBOD CSV files included in data/; scripted tool queries, no LLM",
        "data_hash_encoding": "SHA-256 of CSV bytes with CRLF normalized to LF",
        "data_sha256": {
            p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in sorted((ROOT / "data").glob("*.csv"))
        },
        "traces": [_clean(ask(p["question"], "scripted").to_dict()) for p in PLANS],
    }
    (ROOT / "docs" / "demo-cache.json").write_text(
        json.dumps(cache, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8"
    )
    print(f"Computed {len(cache['traces'])} cached answers from ROBOD.")


if __name__ == "__main__":
    main()
