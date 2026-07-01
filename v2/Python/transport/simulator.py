from __future__ import annotations

import json
import queue
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class SimulatorHub:
    def __init__(self) -> None:
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._lock = threading.Lock()
        self.last_payload: dict[str, Any] = {"state": "success", "source": "simulator", "message": "ready"}

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        subscriber: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=32)
        with self._lock:
            self._subscribers.append(subscriber)
            subscriber.put(dict(self.last_payload))
        return subscriber

    def unsubscribe(self, subscriber: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)

    def publish(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self.last_payload = dict(payload)
            subscribers = list(self._subscribers)

        for subscriber in subscribers:
            try:
                subscriber.put_nowait(dict(payload))
            except queue.Full:
                try:
                    subscriber.get_nowait()
                    subscriber.put_nowait(dict(payload))
                except queue.Empty:
                    pass


class SimulatorEventHandler(BaseHTTPRequestHandler):
    hub: SimulatorHub

    def handle(self) -> None:
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            return None

    def log_message(self, format: str, *args: Any) -> None:
        return None

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/health":
            payload = json.dumps({"ok": True, "detail": "streamglow-simulator"}).encode("utf-8")
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if self.path != "/events":
            self.send_response(404)
            self._send_cors_headers()
            self.end_headers()
            return

        subscriber = self.hub.subscribe()
        self.send_response(200)
        self._send_cors_headers()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        try:
            while True:
                try:
                    payload = subscriber.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
                    continue

                data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                self.wfile.write(f"event: state\ndata: {data}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.hub.unsubscribe(subscriber)


@dataclass
class SimulatorTransport:
    event_host: str = "127.0.0.1"
    event_port: int = 47801
    hub: SimulatorHub = field(default_factory=SimulatorHub)
    _server: ThreadingHTTPServer | None = field(default=None, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)

    def start(self) -> None:
        if self._server is not None:
            return

        handler = type("BoundSimulatorEventHandler", (SimulatorEventHandler,), {"hub": self.hub})
        self._server = ThreadingHTTPServer((self.event_host, self.event_port), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, name="streamglow-simulator-events", daemon=True)
        self._thread.start()
        print(f"StreamGlow simulator events listening on http://{self.event_host}:{self.event_port}/events")

    def send(self, state: str, **metadata: Any) -> bool:
        payload = {"state": state, **{key: value for key, value in metadata.items() if value is not None}}
        self.hub.publish(payload)
        print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        return True

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
