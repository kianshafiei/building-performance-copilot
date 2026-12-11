"""Hosted fallback behaviour; provider calls are mocked, cached evidence is real."""
import hashlib
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from bpc.web import Demo, handler_for


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("BPC_DEMO_MODE", raising=False)
    return Demo()


def test_missing_key_returns_real_cached_evidence(demo):
    original = demo.cache["traces"][0]
    result = demo.answer(original["question"])
    assert result["mode"] == "cached_demo"
    assert result["answer"] == original["answer"]
    assert result["calls"] == original["calls"]
    assert result["calls"]


def test_cache_matches_checked_in_dataset(demo):
    root = Path(__file__).resolve().parents[1]
    for name, expected in demo.cache["data_sha256"].items():
        csv_bytes = (root / "data" / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(csv_bytes).hexdigest() == expected


def test_unknown_question_never_gets_an_unrelated_answer(demo):
    result = demo.answer("Predict tomorrow's occupancy")
    assert result["status"] == "UNSUPPORTED"
    assert result["calls"] == []


def test_quota_error_falls_back_immediately_and_cools_down(demo, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-placeholder")
    calls = []

    def quota(*args, **kwargs):
        calls.append(kwargs)
        raise RuntimeError("Gemini error 429: provider-details-must-not-leak")

    demo.live_ask = quota
    question = demo.cache["traces"][0]["question"]
    result = demo.answer(question)
    assert result["mode"] == "cached_demo"
    assert "provider-details" not in json.dumps(result)
    assert calls == [{"retries": 1}]
    assert demo.answer(question)["mode"] == "cached_demo"
    assert len(calls) == 1


def test_explicit_demo_mode_does_not_call_provider(demo, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-placeholder")
    monkeypatch.setenv("BPC_DEMO_MODE", "true")
    demo.live_ask = lambda *a, **kw: pytest.fail("Demo mode must not call the provider")
    assert demo.answer(demo.cache["traces"][0]["question"])["mode"] == "cached_demo"


def test_live_rate_limit_and_success(demo, monkeypatch):
    from bpc.agent import Turn
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-placeholder")
    calls = []

    def live(question, backend, **kwargs):
        calls.append(question)
        return Turn(question=question, answer="Mock response for routing test", backend=backend)

    demo.live_ask = live
    question = demo.cache["traces"][0]["question"]
    for _ in range(6):
        assert demo.answer(question)["mode"] == "live"
    assert demo.answer(question)["mode"] == "cached_demo"
    assert len(calls) == 6


def test_http_api_and_input_validation(demo):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(demo))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/healthz") as response:
            assert json.load(response)["status"] == "ok"
        body = json.dumps({"question": demo.cache["traces"][0]["question"]}).encode()
        with urlopen(Request(base + "/api/ask", data=body)) as response:
            assert json.load(response)["mode"] == "cached_demo"
        for body in (b"[]", b"{}", b"not-json"):
            with pytest.raises(HTTPError) as error:
                urlopen(Request(base + "/api/ask", data=body))
            assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
