from typing import Any, Optional


EVENT_TO_STATE = {
    "SessionStart": "session_start",
    "UserPromptSubmit": "thinking",
    "UserPromptExpansion": "thinking",
    "PreToolUse": "busy",
    "PostToolUse": "thinking",
    "PostToolUseFailure": "error",
    "PostToolBatch": "thinking",
    "PermissionDenied": "error",
    "PermissionRequest": "alarm",
    "SubagentStart": "thinking",
    "SubagentStop": "thinking",
    "TaskCreated": "busy",
    "TaskCompleted": "thinking",
    "PreCompact": "busy",
    "PostCompact": "thinking",
    "Stop": "success",
    "StopFailure": "error",
    "TeammateIdle": "success",
    "SessionEnd": "off",
}

NOTIFICATION_TO_STATE = {
    "permission_prompt": "alarm",
    "elicitation_dialog": "alarm",
    "idle_prompt": "success",
    "auth_success": "success",
    "elicitation_complete": "thinking",
    "elicitation_response": "thinking",
}


def infer_state(payload: dict[str, Any]) -> Optional[str]:
    event = str(payload.get("hook_event_name") or payload.get("event") or "")

    if event == "Notification":
        notification_type = str(payload.get("notification_type", ""))
        return NOTIFICATION_TO_STATE.get(notification_type, "alarm")

    if event == "Stop":
        background_tasks = payload.get("background_tasks")
        session_crons = payload.get("session_crons")
        if background_tasks or session_crons:
            return "busy"
        return "success"

    return EVENT_TO_STATE.get(event)
