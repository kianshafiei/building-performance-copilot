"""Small hosted demo: static evidence page, optional Gemini, cached fallback."""
import copy
import json
import os
import threading
import time
from collections import deque
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

DOCS = Path(__file__).resolve().parents[1] / "docs"


class Demo:
    def __init__(self, cache_path=DOCS / "demo-cache.json", live_ask=None):
        self.cache = json.loads(Path(cache_path).read_text(encoding="utf-8"))
        self.answers = {t["question"].strip().casefold(): t for t in self.cache["traces"]}
        self.live_ask = live_ask
        self.lock = threading.Lock()
        self.live_slot = threading.BoundedSemaphore(1)
        self.requests = deque()
        self.cooldown_until = 0.0

    def fallback(self, question, reason):
        trace = self.answers.get(question.strip().casefold())
        if trace:
            result = copy.deepcopy(trace)
        else:
            result = {"question": question, "status": "UNSUPPORTED", "calls": [],
                      "answer": "No cached answer matches this question. Choose one of the listed examples."}
        return {**result, "mode": "cached_demo", "reason": reason,
                "cached_at": self.cache["generated_at"]}

    def answer(self, question):
        if os.environ.get("BPC_DEMO_MODE", "").lower() in {"1", "true", "yes"}:
            return self.fallback(question, "Demo mode is enabled; no model request was made.")
        if not os.environ.get("GEMINI_API_KEY"):
            return self.fallback(question, "No host API key is configured; showing a computed cached answer.")
        now = time.monotonic()
        with self.lock:
            while self.requests and now - self.requests[0] >= 60:
                self.requests.popleft()
            if now < self.cooldown_until or len(self.requests) >= 6:
                return self.fallback(question, "Live requests are temporarily limited; showing cached results.")
            if not self.live_slot.acquire(blocking=False):
                return self.fallback(question, "The live model is busy; showing cached results.")
            self.requests.append(now)
        try:
            if self.live_ask is None:
                from bpc.agent import ask
                live_ask = ask
            else:
                live_ask = self.live_ask
            result = live_ask(question, "gemini", retries=1).to_dict()
            return {**result, "mode": "live", "reason": "Live Gemini response with computed evidence."}
        except Exception:
            # Never expose provider error bodies, URLs or credentials to visitors.
            with self.lock:
                self.cooldown_until = time.monotonic() + 60
            return self.fallback(question, "The live model is unavailable or over quota; showing cached results.")
        finally:
            self.live_slot.release()


def handler_for(demo):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(DOCS), **kwargs)

        def log_message(self, format, *args):
            # Do not persist visitor questions or request paths in access logs.
            pass

        def send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if urlsplit(self.path).path == "/healthz":
                self.send_json({"status": "ok", "cached_answers": len(demo.answers)})
            else:
                super().do_GET()

        def do_POST(self):
            if self.path != "/api/ask":
                self.send_json({"error": "Not found"}, 404)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    self.send_json({"error": "Request must be 1–4096 bytes."}, 413)
                    return
                self.connection.settimeout(10)
                payload = json.loads(self.rfile.read(size))
                question = payload.get("question") if isinstance(payload, dict) else None
                if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
                    raise ValueError("Invalid question")
            except (ValueError, OSError):
                self.send_json({"error": "Supply a JSON question of 1–500 characters."}, 400)
                return
            self.send_json(demo.answer(question.strip()))
    return Handler


def main():
    os.environ.setdefault("GEMINI_TIMEOUT", "15")
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), handler_for(Demo()))
    print(f"Building Performance Copilot listening on port {server.server_port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
