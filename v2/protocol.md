# StreamGlow State Protocol v2

## Overview

A simple, AI-tool-agnostic state protocol for visualizing AI assistant status via an ESP32-C3 LED indicator.
This version intentionally has no backward-compatibility burden: it only accepts the JSON state protocol defined below.

---

## State Definitions

Default LED effects follow PromLight quickstart defaults.

| State | Meaning | LED Effect |
|-------|---------|-----------|
| `session_start` | New conversation started | Red, yellow, and green blink once, then green solid |
| `thinking` | Processing: thinking, editing files, running commands | Yellow solid |
| `generating` | AI generating output; treated as processing | Yellow solid |
| `busy` | Tool/command executing; treated as processing | Yellow solid |
| `success` | Completed and currently idle | Green solid |
| `error` | Error occurred in current turn | Red blink |
| `alarm` | Waiting for user confirmation or reply | Yellow blink |
| `off` | Conversation ended | Green long-period breathe |

---

## Transport: TCP

- **Address**: LAN IP of the ESP32-C3 TCP firmware, or `127.0.0.1` for the local daemon
- **Port**: `47800` by default
- **Framing**: One UTF-8 JSON line per message, terminated with `\n`
- **Max frame size**: 512 UTF-8 bytes, including the trailing newline
- **Connection**: Connect → send → read optional response → close

### Request Format

```json
{"state":"thinking","source":"claude","session":"proj-a","message":"Analyzing code"}
```

| Field | Required | Description |
|-------|----------|-------------|
| `state` | Yes | One of the states above |
| `source` | No | AI tool name, e.g. `claude`, `codex`, `cursor` |
| `session` | No | Session ID for future multi-device routing |
| `message` | No | Human-readable log text |

### Response Format

```json
{"ok":true,"state":"thinking","detail":"ok"}
```

---

## Transport: BLE

- **Device Name**: `STREAMGLOW`
- **Service UUID**: `0000FFE0-0000-1000-8000-00805F9B34FB`
- **Characteristic UUID**: `0000FFE1-0000-1000-8000-00805F9B34FB` (Read + Write + Notify)
- **Data**: one UTF-8 JSON line, same format as TCP

Example BLE payload:

```json
{"state":"thinking","source":"codex"}
```

---

## State Mapping — AI Tool Adapters

### Claude Code

| Hook Event | State |
|-----------|-------|
| `SessionStart` | `session_start` |
| `UserPromptSubmit` | `thinking` |
| `UserPromptExpansion` | `thinking` |
| `PreToolUse` | `busy` |
| `PostToolUse` | `thinking` |
| `PostToolUseFailure` | `error` |
| `PermissionDenied` | `error` |
| `PermissionRequest` | `alarm` |
| `Stop` (no background tasks) | `success` |
| `Stop` (with background tasks) | `busy` |
| `StopFailure` | `error` |
| `TeammateIdle` | `success` |
| `SessionEnd` | `off` |
| Notification: `permission_prompt` | `alarm` |
| Notification: `idle_prompt` | `success` |
| Notification: `auth_success` | `success` |

### Codex

| Hook Event | State |
|-----------|-------|
| `session_start` | `session_start` |
| `agent_start` | `thinking` |
| `agent_reasoning` | `thinking` |
| `tool_call_start` | `busy` |
| `tool_call_end` | `thinking` |
| `tool_call_error` | `error` |
| `agent_response` | `generating` |
| `agent_complete` | `success` |
| `agent_error` | `error` |
| `permission_request` | `alarm` |
| `approval_request` | `alarm` |
| `session_end` | `off` |

---

## Extension Points

- Additional transport layers can be added by implementing the same `Transport` interface.
- Additional AI adapters can be added by implementing `infer_state(payload) -> Optional[str]`.
- `session` and `source` are preserved for future routing, metrics, or UI extensions.
