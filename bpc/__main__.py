"""Command line: python -m bpc "your question" [--backend gemini|ollama|scripted] [--json]"""
import argparse
import json

from .agent import ask


def main():
    ap = argparse.ArgumentParser(prog="bpc")
    ap.add_argument("question")
    ap.add_argument("--backend", default="gemini", choices=["gemini", "ollama", "scripted"])
    ap.add_argument("--json", action="store_true", help="print the full trace")
    a = ap.parse_args()
    t = ask(a.question, a.backend)
    if a.json:
        print(json.dumps(t.to_dict(), indent=2, default=str))
        return
    print(f"\n[{t.status}] ({t.backend}: {t.model}, {t.seconds:.1f}s)\n\n{t.answer}\n")
    for c in t.calls:
        r = c["result"]
        print(f"  {r['result_id']} {c['name']}({json.dumps(c['args'])[:120]}) -> {r['status']} {r.get('message', '')[:120]}")


if __name__ == "__main__":
    main()
