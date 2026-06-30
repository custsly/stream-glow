from typing import Any, Optional


EVENT_TO_STATE = {
    "session_start": "session_start",
    "agent_start": "thinking",
    "agent_reasoning": "thinking",
    "agent_thinking": "thinking",
    "agent_response": "generating",
    "response_start": "generating",
    "tool_call_start": "busy",
    "tool_start": "busy",
    "exec_start": "busy",
    "tool_call_end": "thinking",
    "tool_end": "thinking",
    "exec_end": "thinking",
    "tool_call_error": "error",
    "tool_error": "error",
    "agent_complete": "success",
    "task_complete": "success",
    "agent_error": "error",
    "error": "error",
    "permission_request": "alarm",
    "approval_request": "alarm",
    "session_end": "off",
}


def infer_state(payload: dict[str, Any]) -> Optional[str]:
    event = str(
        payload.get("hook_event_name")
        or payload.get("event")
        or payload.get("type")
        or payload.get("name")
        or ""
    )
    event = event.strip()

    if not event:
        return None

    direct = EVENT_TO_STATE.get(event)
    if direct:
        return direct

    lowered = event.lower().replace(".", "_").replace("-", "_")
    return EVENT_TO_STATE.get(lowered)
