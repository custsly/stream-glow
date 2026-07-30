from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass, field
from typing import Any


DEFAULT_SERVICE_UUID = "0000FFE0-0000-1000-8000-00805F9B34FB"
DEFAULT_CHARACTERISTIC_UUID = "0000FFE1-0000-1000-8000-00805F9B34FB"
MAX_FRAME_BYTES = 512


@dataclass
class BleTransport:
    device_name: str = "STREAMGLOW"
    characteristic_uuid: str = DEFAULT_CHARACTERISTIC_UUID
    scan_timeout: float = 5.0
    write_timeout: float = 5.0
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _loop: asyncio.AbstractEventLoop | None = field(default=None, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)
    _device: Any | None = field(default=None, init=False)
    _client: Any | None = field(default=None, init=False)
    _closed: bool = field(default=False, init=False)

    def send(self, state: str, **metadata: Any) -> bool:
        payload = {"state": state, **{key: value for key, value in metadata.items() if value is not None}}
        message = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        if len(message.encode("utf-8")) > MAX_FRAME_BYTES:
            print("BLE send failed: payload-too-large")
            return False

        with self._lock:
            if self._closed:
                print("BLE send failed: transport is closed")
                return False
            self._ensure_loop()
            assert self._loop is not None
            future = asyncio.run_coroutine_threadsafe(self._send_async(message), self._loop)
            try:
                return future.result(timeout=self.scan_timeout + self.write_timeout + 3.0)
            except Exception as exc:
                print(f"BLE send failed: {exc}")
                future.cancel()
                self._reset_client()
                return False

    def _ensure_loop(self) -> None:
        if self._loop and self._loop.is_running():
            return

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="streamglow-ble-loop", daemon=True)
        self._thread.start()

    def _run_loop(self) -> None:
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    async def _send_async(self, message: str) -> bool:
        client = await self._ensure_client()
        if client is None:
            return False

        try:
            await client.write_gatt_char(self.characteristic_uuid, message.encode("utf-8"), response=True)
            return True
        except Exception as exc:
            print(f"BLE write failed: {exc}")
            await self._disconnect_client()
            return False

    async def _ensure_client(self) -> Any | None:
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError:
            print("BLE send failed: missing dependency 'bleak'. Install with: uv sync")
            return None

        if self._client is not None:
            try:
                if self._client.is_connected:
                    return self._client
            except Exception:
                await self._disconnect_client()

        if self._device is None:
            self._device = await BleakScanner.find_device_by_filter(
                lambda candidate, _: candidate.name == self.device_name,
                timeout=self.scan_timeout,
            )
            if self._device is None:
                print(f"BLE send failed: device not found: {self.device_name}")
                return None

        try:
            self._client = BleakClient(self._device, timeout=self.write_timeout)
            await self._client.connect()
            return self._client
        except Exception as exc:
            print(f"BLE connect failed: {exc}")
            self._device = None
            await self._disconnect_client()
            return None

    def _reset_client(self) -> None:
        if not self._loop or not self._loop.is_running():
            self._client = None
            return
        future = asyncio.run_coroutine_threadsafe(self._disconnect_client(), self._loop)
        try:
            future.result(timeout=2.0)
        except Exception:
            pass

    async def _disconnect_client(self) -> None:
        client = self._client
        self._client = None
        if client is None:
            return
        try:
            if client.is_connected:
                await client.disconnect()
        except Exception:
            pass

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._loop and self._loop.is_running():
                future = asyncio.run_coroutine_threadsafe(self._disconnect_client(), self._loop)
                try:
                    future.result(timeout=2.0)
                except Exception:
                    pass
                self._loop.call_soon_threadsafe(self._loop.stop)
            if self._thread is not None:
                self._thread.join(timeout=2.0)
            if self._loop is not None:
                self._loop.close()
            self._loop = None
            self._thread = None
            self._device = None
