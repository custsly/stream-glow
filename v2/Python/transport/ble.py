import asyncio
import json
from dataclasses import dataclass
from typing import Any


DEFAULT_SERVICE_UUID = "0000FFE0-0000-1000-8000-00805F9B34FB"
DEFAULT_CHARACTERISTIC_UUID = "0000FFE1-0000-1000-8000-00805F9B34FB"


@dataclass
class BleTransport:
    device_name: str = "STREAMGLOW"
    characteristic_uuid: str = DEFAULT_CHARACTERISTIC_UUID
    scan_timeout: float = 5.0
    write_timeout: float = 5.0

    def send(self, state: str, **metadata: Any) -> bool:
        payload = {"state": state, **{key: value for key, value in metadata.items() if value is not None}}
        return asyncio.run(self._send_async(payload))

    async def _send_async(self, payload: dict[str, Any]) -> bool:
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError:
            print("BLE send failed: missing dependency 'bleak'. Install with: uv sync")
            return False

        try:
            device = await BleakScanner.find_device_by_filter(
                lambda candidate, _: candidate.name == self.device_name,
                timeout=self.scan_timeout,
            )
            if device is None:
                print(f"BLE send failed: device not found: {self.device_name}")
                return False

            message = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
            async with BleakClient(device, timeout=self.write_timeout) as client:
                await client.write_gatt_char(self.characteristic_uuid, message.encode("utf-8"), response=True)
            return True
        except Exception as exc:
            print(f"BLE send failed: {exc}")
            return False

    def close(self) -> None:
        return None
