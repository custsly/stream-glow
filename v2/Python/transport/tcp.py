import json
import socket
from dataclasses import dataclass
from typing import Any

MAX_FRAME_BYTES = 512


@dataclass
class TcpTransport:
    host: str
    port: int = 47800
    timeout: float = 0.35

    def send(self, state: str, **metadata: Any) -> bool:
        payload = {"state": state, **{key: value for key, value in metadata.items() if value is not None}}
        message = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        if len(message.encode("utf-8")) > MAX_FRAME_BYTES:
            print("TCP send failed: payload-too-large")
            return False

        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
                sock.settimeout(self.timeout)
                sock.sendall(message.encode("utf-8"))
                try:
                    response = sock.recv(MAX_FRAME_BYTES)
                    if not response:
                        print("TCP send failed: empty response")
                        return False
                    payload = json.loads(response.decode("utf-8"))
                    return bool(payload.get("ok"))
                except (OSError, json.JSONDecodeError) as exc:
                    print(f"TCP send failed: bad response: {exc}")
                    return False
        except OSError as exc:
            print(f"TCP send failed: {exc}")
            return False

    def close(self) -> None:
        return None
