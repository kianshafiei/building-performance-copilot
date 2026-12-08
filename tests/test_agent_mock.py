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
