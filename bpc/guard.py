"""Check that every number in the final answer is backed by a tool result.

The model is allowed to restate numbers, round them and compute simple ratios
the tools already returned; it is not allowed to introduce figures of its own.
"""
import json
import re

from .catalog import ROOMS

NUM = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])-?\d+(?:\.\d+)?")


def _numbers_in(obj) -> list[float]:
    out = []
    for m in NUM.finditer(json.dumps(obj, default=str)):
        try:
            out.append(float(m.group().replace(",", "")))
        except ValueError:
            pass
    return out


def _allowed(results: list[dict]) -> list[float]:
    base = []
    for r in results:
        base += _numbers_in(r.get("rows", [])) + _numbers_in(r.get("args", {}))
    return base + _numbers_in(ROOMS)


UNIT_AFTER = re.compile(r"\s*(%|percent|kwh|kWh|ppm|°c|degc|lux|m3/h|m²|m2|people|occupant|hours?|h\b)", re.I)
LENIENT = list(range(0, 25)) + [30, 45, 60, 95, 100, 1000]


def unsupported_numbers(answer: str, results: list[dict]) -> list[str]:
    """Numbers in the answer that cannot be matched to any tool output (within rounding)."""
    strict = _allowed(results)
    text = re.sub(r"\[R\d+\]", "", answer)                      # citations
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?", "", text)  # dates/times
    text = re.sub(r"\b\d{1,2}:\d{2}\b", "", text)               # clock times
    text = re.sub(r"\b(?:19|20)\d{2}\b(?![.,]\d)(?!\s*(?:kwh|%|ppm|people|occupants|lux))", "", text, flags=re.I)  # years
    text = re.sub(r"\b(?:Room|room|Rooms|rooms)\s+\d(?:\s*(?:,|and|&|-)\s*\d)*", "", text)
    text = re.sub(r"\bCO2|PM2\.5|pm2\.5|CO₂", "", text)
    bad = []
    for m in NUM.finditer(text):
        s = m.group()
        v = float(s.replace(",", ""))
        dec = len(s.split(".")[1]) if "." in s else 0
        tol = 0.5 * 10 ** (-dec)
        if dec == 0 and abs(v) >= 100:              # "700" may be a rounded 703.99
            z = len(s.replace(",", "").rstrip("0")) if "." not in s else len(s)
            tol = max(tol, 0.5 * 10 ** (len(s.replace(",", "").lstrip("-")) - z))
        tol = max(tol, abs(v) * 0.005) + 1e-9
        has_unit = bool(UNIT_AFTER.match(text, m.end()))
        pool = strict if has_unit else strict + LENIENT
        if not any(abs(v - a) <= tol for a in pool):
            bad.append(s)
    return bad
