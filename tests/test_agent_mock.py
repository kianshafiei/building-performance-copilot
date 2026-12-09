"""Exercise the Gemini and Ollama loops against fake HTTP responses (no network)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpc.agent as A  # noqa: E402


class R:
    def __init__(self, j): self._j, self.status_code, self.text = j, 200, ""
    def json(self): return self._j
    def raise_for_status(self): pass


def test_gemini_loop(monkeypatch):
    sent = []
    replies = [
        {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "occupancy_energy", "args": {}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "Lecture Room 1 used 55% of its electricity while empty [R1]."}]}}]},
    ]
    monkeypatch.setattr(A.requests, "post", lambda url, headers, json, timeout: (sent.append(json), R(replies[len(sent) - 1]))[1])
    t = A.ask("Which rooms waste energy?", "gemini", key="x")
    assert t.calls[0]["name"] == "occupancy_energy" and t.status == "ANSWERED" and not t.unsupported
    assert sent[1]["contents"][2]["parts"][0]["functionResponse"]["name"] == "occupancy_energy"
    assert "functionDeclarations" in sent[0]["tools"][0]


def test_gemini_flags_invented_number(monkeypatch):
    replies = [
        {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "occupancy_energy", "args": {}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "Switching off would save 37% [R1]."}]}}]},
    ]
    it = iter(replies)
    monkeypatch.setattr(A.requests, "post", lambda *a, **k: R(next(it)))
    t = A.ask("savings?", "gemini", key="x")
    assert t.unsupported == ["37"] and t.status == "PARTIAL"


def test_ollama_loop(monkeypatch):
    replies = iter([
        {"choices": [{"message": {"role": "assistant", "tool_calls": [{"id": "1", "function": {"name": "aggregate", "arguments": '{"metric":"air_temperature","op":"sum"}'}}]}}]},
        {"choices": [{"message": {"role": "assistant", "content": "Temperatures cannot be summed; use an average instead."}}]},
    ])
    monkeypatch.setattr(A.requests, "post", lambda *a, **k: R(next(replies)))
    t = A.ask("total temperature?", "ollama")
    assert t.calls[0]["result"]["status"] == "UNSUPPORTED" and t.status == "UNSUPPORTED"


def test_nan_results_are_sent_as_null():
    import math
    from bpc.agent import _clean
    out = _clean({"rows": [{"value": float("nan")}, {"value": float("inf")}, {"value": 1.5}], "n": 2})
    assert out["rows"][0]["value"] is None and out["rows"][1]["value"] is None and out["rows"][2]["value"] == 1.5
    import json
    json.dumps(out, allow_nan=False)


def test_gemini_retries_after_rate_limit(monkeypatch):
    import bpc.agent as A

    class R:
        def __init__(self, code, body):
            self.status_code, self.text, self._b = code, body, body
        def json(self):
            import json
            return json.loads(self._b)

    replies = [R(429, '{"error": {"details": [{"retryDelay": "0s"}]}}'),
               R(200, '{"candidates": [{"content": {"role": "model", "parts": [{"text": "ok"}]}}]}')]
    monkeypatch.setattr(A.requests, "post", lambda *a, **k: replies.pop(0))
    monkeypatch.setattr(A.time, "sleep", lambda s: None)
    g = A.Gemini(key="test")
    assert g.run("hi", A.Turn(question="hi")) == "ok"
    assert not replies


def test_years_are_not_flagged_as_unverified():
    from bpc.guard import unsupported_numbers
    assert unsupported_numbers("The data covers Sep to Dec 2021 only.", []) == []
    assert unsupported_numbers("It used 2021 kWh.", []) == ["2021"]


def test_model_refusal_sets_status(monkeypatch):
    import bpc.agent as A

    class Fake:
        name, model = "fake", "fake"
        def run(self, q, turn):
            turn.calls.append({"name": "list_rooms", "args": {}, "result": {"status": "ANSWERED", "rows": []}})
            return "Cannot be answered from this data: supply airflow is not measured in Lecture Room 1."
    monkeypatch.setitem(A.BACKENDS, "fake", Fake)
    assert A.ask("airflow per person?", "fake").status == "INSUFFICIENT_DATA"
