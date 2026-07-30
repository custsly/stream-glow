#!/usr/bin/env python3
import argparse
import importlib
import json
import queue
import socket
import socketserver
import sys
import threading
from pathlib import Path
from typing import Any, Optional, Protocol

from transport.ble import BleTransport, DEFAULT_CHARACTERISTIC_UUID
from transport.simulator import SimulatorTransport
from transport.tcp import TcpTransport

VALID_STATES = {"session_start", "off", "thinking", "generating", "busy", "success", "error", "alarm"}
DEFAULT_LOCAL_HOST = "127.0.0.1"
DEFAULT_LOCAL_PORT = 47800
MAX_FRAME_BYTES = 512
LOCAL_READ_TIMEOUT = 2.0
SEND_QUEUE_SIZE = 128


class Transport(Protocol):
    def send(self, state: str, **metadata: Any) -> bool: ...
    def close(self) -> None: ...


class QueuedTransport:
    def __init__(self, transport: Transport, maxsize: int = SEND_QUEUE_SIZE):
        self._transport = transport
        self._queue: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=maxsize)
        self._thread = threading.Thread(target=self._run, name="streamglow-transport-worker", daemon=True)
        self._closed = False
        self._thread.start()

    def send(self, state: str, **metadata: Any) -> bool:
        if self._closed:
            return False

        done = threading.Event()
        item: dict[str, Any] = {
            "state": state,
            "metadata": metadata,
            "done": done,
            "ok": False,
        }
        try:
            self._queue.put(item, timeout=LOCAL_READ_TIMEOUT)
        except queue.Full:
            print("send queue is full", file=sys.stderr)
            return False

        done.wait()
        return bool(item["ok"])

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._queue.put(None, timeout=LOCAL_READ_TIMEOUT)
        except queue.Full:
            pass
        self._thread.join(timeout=LOCAL_READ_TIMEOUT)
        self._transport.close()

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            try:
                item["ok"] = self._transport.send(item["state"], **item["metadata"])
            finally:
                item["done"].set()


def load_stdin_json() -> dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}


def load_config(path: Optional[str]) -> dict[str, Any]:
    if not path:
        return {}
    config_path = Path(path).expanduser()
    if not config_path.exists():
        raise FileNotFoundError(f"config not found: {config_path}")
    return json.loads(config_path.read_text(encoding="utf-8"))


def parse_protocol_message(raw: str) -> dict[str, Any]:
    if len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
        raise ValueError("payload-too-large")

    text = raw.strip()
    if not text:
        return {}

    if text.startswith("{"):
        payload = json.loads(text)
        if not isinstance(payload, dict):
            raise ValueError("JSON payload must be an object")
        return payload

    raise ValueError("protocol message must be a JSON object line")


def normalize_state(state: Any) -> Optional[str]:
    if state is None:
        return None
    value = str(state).strip().lower()
    aliases = {
        "ai": "generating",
        "generate": "generating",
        "streaming": "generating",
        "command": "busy",
        "executing": "busy",
        "tool": "busy",
        "ok": "success",
        "done": "success",
        "complete": "success",
        "failed": "error",
        "fail": "error",
        "blocked": "alarm",
        "permission": "alarm",
        "idle": "off",
        "close": "off",
    }
    value = aliases.get(value, value)
    if value in VALID_STATES:
        return value
    return None


def daemon_config(config: dict[str, Any]) -> dict[str, Any]:
    return config.get("daemon", {}) if isinstance(config.get("daemon", {}), dict) else {}


def get_local_port(args: argparse.Namespace, config: dict[str, Any]) -> int:
    daemon_port = daemon_config(config).get("port")
    return args.local_port if args.local_port is not None else daemon_port if daemon_port is not None else DEFAULT_LOCAL_PORT


def get_local_host(args: argparse.Namespace, config: dict[str, Any]) -> str:
    daemon_host = daemon_config(config).get("host")
    return args.local_host if args.local_host is not None else daemon_host if daemon_host is not None else DEFAULT_LOCAL_HOST


def get_arg_or_config(value: Any, config_value: Any, default: Any) -> Any:
    return value if value is not None else config_value if config_value is not None else default


def load_adapter(name: str):
    return importlib.import_module(f"adapters.{name}")


def infer_state(payload: dict[str, Any], adapter_name: str, explicit_state: Optional[str] = None) -> Optional[str]:
    state = normalize_state(explicit_state or payload.get("state"))
    if state:
        return state

    adapter = load_adapter(adapter_name)
    return normalize_state(adapter.infer_state(payload))


def create_transport(args: argparse.Namespace, config: dict[str, Any], *, start_simulator: bool = True) -> Transport:
    transport_name = args.transport or config.get("transport") or "tcp"

    if transport_name == "tcp":
        tcp_config = config.get("tcp", {})
        return TcpTransport(
            host=get_arg_or_config(args.host, tcp_config.get("host"), "127.0.0.1"),
            port=get_arg_or_config(args.port, tcp_config.get("port"), 47800),
            timeout=get_arg_or_config(args.timeout, tcp_config.get("timeout"), 0.35),
        )

    if transport_name == "ble":
        ble_config = config.get("ble", {})
        return BleTransport(
            device_name=get_arg_or_config(args.ble_device, ble_config.get("device_name"), "STREAMGLOW"),
            characteristic_uuid=get_arg_or_config(args.ble_char, ble_config.get("characteristic_uuid"), DEFAULT_CHARACTERISTIC_UUID),
            scan_timeout=get_arg_or_config(args.scan_timeout, ble_config.get("scan_timeout"), 5.0),
            write_timeout=get_arg_or_config(args.timeout, ble_config.get("write_timeout"), 5.0),
        )

    if transport_name == "simulator":
        if not start_simulator:
            raise ValueError("send --transport simulator would create a private transient event server; start `bridge.py serve --transport simulator` and send to that daemon instead")
        simulator_config = config.get("simulator", {})
        transport = SimulatorTransport(
            event_host=get_arg_or_config(args.simulator_host, simulator_config.get("host"), "127.0.0.1"),
            event_port=get_arg_or_config(args.simulator_port, simulator_config.get("port"), 47801),
        )
        transport.start()
        return transport

    raise ValueError(f"unsupported transport: {transport_name}")


def send_local(payload: dict[str, Any], host: str, port: int, timeout: float) -> bool:
    message = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    if len(message.encode("utf-8")) > MAX_FRAME_BYTES:
        print("local daemon send failed: payload-too-large", file=sys.stderr)
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(message.encode("utf-8"))
            try:
                response = sock.recv(MAX_FRAME_BYTES)
                if not response:
                    return False
                payload = json.loads(response.decode("utf-8"))
                return bool(payload.get("ok"))
            except (OSError, json.JSONDecodeError):
                return False
    except OSError as exc:
        print(f"local daemon send failed: {exc}", file=sys.stderr)
        return False


def command_send(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    state = normalize_state(args.state)
    if not state:
        print(f"invalid state: {args.state}", file=sys.stderr)
        return 2

    if (args.transport or config.get("transport")) == "simulator":
        print(
            "send --transport simulator is disabled because it cannot reach an existing browser session; "
            "start `bridge.py serve --transport simulator` and use `bridge.py hook --state ...` or write JSON to the daemon port instead",
            file=sys.stderr,
        )
        return 2

    transport = create_transport(args, config, start_simulator=False)
    ok = transport.send(state, source=args.source, session=args.session, message=args.message)
    transport.close()
    print(f"{'ok' if ok else 'error'} {state}")
    return 0 if ok else 1


def command_hook(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    adapter_name = args.adapter or config.get("adapter", "claude")
    payload = {} if args.state else load_stdin_json()
    state = infer_state(payload, adapter_name, args.state)
    if not state:
        return 0

    if args.direct:
        if (args.transport or config.get("transport")) == "simulator":
            print(
                "hook --direct --transport simulator is disabled because it would create a private transient event server; "
                "start `bridge.py serve --transport simulator` and send to that daemon instead",
                file=sys.stderr,
            )
            return 2

        transport = create_transport(args, config)
        ok = transport.send(
            state,
            source=args.source or adapter_name,
            session=args.session or payload.get("session_id") or payload.get("session"),
            message=args.message or payload.get("message"),
        )
        transport.close()
        return 0 if ok else 1

    local_host = get_local_host(args, config)
    local_port = get_local_port(args, config)
    ok = send_local(
        {
            "state": state,
            "source": args.source or adapter_name,
            "session": args.session or payload.get("session_id") or payload.get("session"),
            "message": args.message or payload.get("message"),
        },
        local_host,
        local_port,
        args.timeout if args.timeout is not None else 0.35,
    )
    return 0 if ok else 1


class StatusLightRequestHandler(socketserver.StreamRequestHandler):
    def setup(self) -> None:
        super().setup()
        self.request.settimeout(LOCAL_READ_TIMEOUT)

    def handle(self) -> None:
        try:
            line = self.rfile.readline(MAX_FRAME_BYTES + 1).decode("utf-8", errors="replace")
            payload = parse_protocol_message(line)
            state = normalize_state(payload.get("state"))
            if not state:
                self.wfile.write(b'{"ok":false,"detail":"bad-state"}\n')
                return

            ok = self.server.transport.send(  # type: ignore[attr-defined]
                state,
                source=payload.get("source"),
                session=payload.get("session"),
                message=payload.get("message"),
            )
            response = {"ok": ok, "state": state, "detail": "ok" if ok else "transport-error"}
            self.wfile.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
        except Exception as exc:
            response = {"ok": False, "detail": str(exc)}
            self.wfile.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))


class StatusLightServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False

    def __init__(self, server_address: tuple[str, int], request_handler_class, transport: Transport):
        super().__init__(server_address, request_handler_class)
        self.transport = transport


def command_serve(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    local_host = get_local_host(args, config)
    local_port = get_local_port(args, config)
    reject_tcp_self_forwarding(args, config, local_host, local_port)
    transport = QueuedTransport(create_transport(args, config))

    try:
        with StatusLightServer((local_host, local_port), StatusLightRequestHandler, transport) as server:
            print(f"StreamGlow daemon listening on {local_host}:{local_port}")
            print(f"Transport: {args.transport or config.get('transport') or 'tcp'}")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nStopping daemon")
    finally:
        transport.close()
    return 0


def reject_tcp_self_forwarding(args: argparse.Namespace, config: dict[str, Any], local_host: str, local_port: int) -> None:
    transport_name = args.transport or config.get("transport") or "tcp"
    if transport_name != "tcp":
        return

    tcp_config = config.get("tcp", {})
    device_host = get_arg_or_config(args.host, tcp_config.get("host"), "127.0.0.1")
    device_port = get_arg_or_config(args.port, tcp_config.get("port"), 47800)
    if int(device_port) != int(local_port):
        return

    if hosts_overlap(local_host, device_host):
        raise ValueError(
            "tcp transport target matches the local daemon address; "
            "pass the ESP32 LAN IP with --host or change --local-port"
        )


def hosts_overlap(left: str, right: str) -> bool:
    if left in {"0.0.0.0", "::", ""}:
        return True
    try:
        left_infos = socket.getaddrinfo(left, None, type=socket.SOCK_STREAM)
        right_infos = socket.getaddrinfo(right, None, type=socket.SOCK_STREAM)
        left_addrs = {info[4][0] for info in left_infos}
        right_addrs = {info[4][0] for info in right_infos}
        return bool(left_addrs & right_addrs)
    except OSError:
        return left == right


def add_common_transport_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", help="Path to config JSON")
    parser.add_argument("--transport", choices=["tcp", "ble", "simulator"], help="Device transport")
    parser.add_argument("--host", help="TCP device host")
    parser.add_argument("--port", type=int, help="TCP device port")
    parser.add_argument("--timeout", type=float, help="TCP/BLE timeout seconds")
    parser.add_argument("--ble-device", help="BLE device name")
    parser.add_argument("--ble-char", help="BLE characteristic UUID")
    parser.add_argument("--scan-timeout", type=float, help="BLE scan timeout seconds")
    parser.add_argument("--simulator-host", help="Simulator event server host")
    parser.add_argument("--simulator-port", type=int, help="Simulator event server port")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="StreamGlow v2 bridge")
    subparsers = parser.add_subparsers(dest="command", required=True)

    send_parser = subparsers.add_parser("send", help="Send a state to the device")
    add_common_transport_args(send_parser)
    send_parser.add_argument("--state", required=True, help="State to send")
    send_parser.add_argument("--source", help="AI tool source")
    send_parser.add_argument("--session", help="Session ID")
    send_parser.add_argument("--message", help="Message for logs")
    send_parser.set_defaults(func=command_send)

    hook_parser = subparsers.add_parser("hook", help="Read hook payload from stdin and report state")
    add_common_transport_args(hook_parser)
    hook_parser.add_argument("--adapter", choices=["claude", "codex"], help="Hook adapter")
    hook_parser.add_argument("--state", help="Override inferred state")
    hook_parser.add_argument("--source", help="AI tool source")
    hook_parser.add_argument("--session", help="Session ID")
    hook_parser.add_argument("--message", help="Message for logs")
    hook_parser.add_argument("--direct", action="store_true", help="Send directly to device instead of local daemon")
    hook_parser.add_argument("--local-host", help="Local daemon host; defaults to daemon.host in config or 127.0.0.1")
    hook_parser.add_argument("--local-port", type=int, help="Local daemon port; defaults to daemon.port in config or 47800")
    hook_parser.set_defaults(func=command_hook)

    serve_parser = subparsers.add_parser("serve", help="Run local protocol daemon and forward to device")
    add_common_transport_args(serve_parser)
    serve_parser.add_argument("--local-host", help="Local protocol host; defaults to daemon.host in config or 127.0.0.1")
    serve_parser.add_argument("--local-port", type=int, help="Local protocol port; defaults to daemon.port in config or 47800")
    serve_parser.set_defaults(func=command_serve)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
