import json
import socket
from dataclasses import dataclass
from typing import Any


@dataclass
class TcpTransport:
    host: str
    port: int = 47800
    timeout: float = 0.35

    def send(self, state: str, **metadata: Any) -> bool:
        payload = {"state": state, **{key: value for key, value in metadata.items() if value is not None}}
        message = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"

        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
                sock.settimeout(self.timeout)
                sock.sendall(message.encode("utf-8"))
                try:
                    sock.recv(512)
                except OSError:
                    pass
            return True
        except OSError as exc:
            print(f"TCP send failed: {exc}")
            return False

    def close(self) -> None:
        return None
