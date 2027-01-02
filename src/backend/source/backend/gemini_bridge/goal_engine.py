"""Persistent Goal mode engine and MCP tools for Gemini Bridge."""
from __future__ import annotations

import re
import secrets
import time
from pathlib import Path

from .settings import goal_mode_enabled, read_json, read_preferences, state_lock, write_json

_TOOL_LIMIT_PATTERNS = (
    re.compile(r"工具调用.{0,8}(?:上限|用完|次数已满|达到限制)", re.I),
    re.compile(r"本轮.{0,10}(?:调用|工具).{0,8}(?:上限|用完|已达)", re.I),
    re.compile(r"回复\s*[「\"'“]?继续[」\"'”]?\s*(?:以|来)?\s*(?:继续|完成)?", re.I),
    re.compile(r"tool[\s_-]?call(?:s)?\s+limit", re.I),
    re.compile(r"maximum\s+number\s+of\s+tool\s+calls", re.I),
    re.compile(r"reached\s+the\s+limit\s+of\s+tool", re.I),
    re.compile(r"(?:reply|type|say)\s+[\"'`]?continue[\"'`]?\s+to\s+proceed", re.I),
)


def is_tool_limit_pause(text: str) -> bool:
    """Detect whether Gemini paused due to a per-turn tool-call limit."""
    sample = str(text or "").strip()
    if not sample:
        return False
    return any(pat.search(sample) for pat in _TOOL_LIMIT_PATTERNS)


def build_goal_continue_prompt(goal: dict | None, connector_name: str = "") -> str:
    """Single source of truth for Goal continuation prompts."""
    if not isinstance(goal, dict):
        return ""
    objective = str(goal.get("objective") or "").strip()
    if not objective:
        return ""
    criteria = goal.get("criteria") if isinstance(goal.get("criteria"), list) else []
    criteria_text = ("；验收标准：" + " / ".join(str(c) for c in criteria[:6])) if criteria else ""
    body = (
        f"继续完成目标：{objective}{criteria_text}。"
        "只要无硬性阻塞，请持续执行并轮询运行中的命令，不要停下等待回复；全部验收通过后调用 goal_finish。"
    )
    clean_conn = str(connector_name or "").strip().lstrip("@")
    return f"@{clean_conn} {body}" if clean_conn else body


def check_and_handle_tool_limit_pause(directory: str | Path, text: str = "", *, client: str = "web") -> dict:
    """Backend check for tool-call-limit pause and Goal auto-continue decision."""
    detected = is_tool_limit_pause(text)
    enabled = goal_mode_enabled(directory)
    record = get_active_goal(directory)
    prefs = read_preferences(directory)
    connector = str(prefs.get("connectorName") or "Gemini Bridge").strip().lstrip("@") or "Gemini Bridge"
    if not detected:
        return {
            "detected": False, "goalModeEnabled": enabled, "shouldContinue": False,
            "reason": "not_tool_limit", "goal": record, "connectorName": connector,
        }
    if not enabled:
        return {
            "detected": True, "goalModeEnabled": False, "shouldContinue": False,
            "reason": "goal_mode_disabled", "goal": record, "connectorName": connector,
        }
    if record is None or record.get("status") != "active":
        return {
            "detected": True, "goalModeEnabled": True, "shouldContinue": False,
            "reason": "no_active_goal", "goal": record, "connectorName": connector,
        }
    # Do not increment turnCount prematurely here; record owner/lease so desktop watcher yields.
    updated = update_goal(
        directory,
        next_hint="检测到 Gemini 因工具调用上限暂停，准备自动续跑。",
        owner_client=client,
        mark_nudged=True,
    )
    if updated is None or updated.get("status") != "active":
        return {
            "detected": True, "goalModeEnabled": True, "shouldContinue": False,
            "reason": "no_active_goal", "goal": updated, "connectorName": connector,
        }
    prompt = build_goal_continue_prompt(updated, connector_name="")
    return {
        "detected": True,
        "goalModeEnabled": True,
        "shouldContinue": True,
        "reason": "tool_limit_auto_continue",
        "prompt": prompt,
        "connectorName": connector,
        "goal": updated,
    }

GOAL_FILENAME = "active_goal.json"
VALID_STATUSES = ("active", "paused", "blocked", "done")
GOAL_TOOLS = {"goal_start", "goal_status", "goal_update", "goal_finish"}
MAX_STEPS = 40
MAX_CRITERIA = 20
DEFAULT_MAX_TURNS = 15


def _goal_path(directory: str | Path) -> Path:
    return Path(directory) / GOAL_FILENAME


def _normalize_criteria(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else str(raw).replace("\r", "").splitlines()
    out: list[str] = []
    for item in items:
        text = str(item or "").strip().lstrip("-*• ").strip()
        if text:
            out.append(text[:240])
        if len(out) >= MAX_CRITERIA:
            break
    return out


def get_active_goal(directory: str | Path) -> dict | None:
    """Read the persisted Goal record if present and valid."""
    try:
        raw = read_json(_goal_path(directory), None)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(raw, dict) or not raw.get("goalId") or not raw.get("objective"):
        return None
    return raw


def start_goal(
    directory: str | Path,
    objective: str,
    *,
    criteria: str | list[str] | None = None,
    max_turns: int = DEFAULT_MAX_TURNS,
) -> dict:
    """Create and persist a new active Goal."""
    clean_obj = str(objective or "").strip()
    if not clean_obj:
        raise ValueError("Goal objective cannot be empty.")
    bounded_turns = max(1, min(int(max_turns), 50))
    now = int(time.time())
    record = {
        "goalId": f"GOAL-{secrets.token_hex(4).upper()}",
        "objective": clean_obj[:1000],
        "criteria": _normalize_criteria(criteria),
        "status": "active",
        "turnCount": 0,
        "maxTurns": bounded_turns,
        "completedSteps": [],
        "nextHint": "",
        "summary": "",
        "createdAt": now,
        "updatedAt": now,
    }
    base = Path(directory)
    base.mkdir(parents=True, exist_ok=True)
    with state_lock(base / "goal"):
        write_json(_goal_path(base), record)
    return record


def update_goal(
    directory: str | Path,
    *,
    completed_step: str | None = None,
    next_hint: str | None = None,
    status: str | None = None,
    bump_turn: bool = False,
    owner_client: str | None = None,
    mark_nudged: bool = False,
) -> dict | None:
    """Update progress, status, or turn counter of the active Goal."""
    base = Path(directory)
    base.mkdir(parents=True, exist_ok=True)
    with state_lock(base / "goal"):
        record = get_active_goal(base)
        if record is None:
            return None
        if completed_step is not None:
            step = str(completed_step).strip()
            if step:
                steps = list(record.get("completedSteps") or [])
                steps.append(step[:300])
                record["completedSteps"] = steps[-MAX_STEPS:]
        if next_hint is not None:
            record["nextHint"] = str(next_hint).strip()[:400]
        if bump_turn and record.get("status") == "active":
            record["turnCount"] = int(record.get("turnCount") or 0) + 1
        if owner_client is not None and str(owner_client).strip():
            record["ownerClient"] = str(owner_client).strip().lower()[:32]
        if mark_nudged:
            record["lastNudgedAt"] = int(time.time())
        if status is not None and status.strip():
            norm = status.strip().lower()
            if norm not in VALID_STATUSES:
                raise ValueError(f"Unsupported goal status: {status!r}")
            record["status"] = norm
        record["updatedAt"] = int(time.time())
        write_json(_goal_path(base), record)
        return record


def finish_goal(directory: str | Path, summary: str = "") -> dict | None:
    """Mark the current Goal as completed."""
    base = Path(directory)
    base.mkdir(parents=True, exist_ok=True)
    with state_lock(base / "goal"):
        record = get_active_goal(base)
        if record is None:
            return None
        record["status"] = "done"
        record["summary"] = str(summary or "").strip()[:1000]
        record["updatedAt"] = int(time.time())
        write_json(_goal_path(base), record)
        return record


def clear_goal(directory: str | Path) -> dict:
    """Remove the persisted Goal file."""
    base = Path(directory)
    base.mkdir(parents=True, exist_ok=True)
    with state_lock(base / "goal"):
        path = _goal_path(base)
        existed = path.is_file()
        path.unlink(missing_ok=True)
        return {"cleared": existed}


def goal_anchor_snippet(directory: str | Path) -> dict | None:
    """Return a compact active-goal summary suitable for anchoring context."""
    record = get_active_goal(directory)
    if not record or record.get("status") != "active":
        return None
    return {
        "goal_id": record["goalId"],
        "objective": record["objective"],
        "criteria": record.get("criteria") or [],
        "turn": int(record.get("turnCount") or 0),
        "completed_steps": (record.get("completedSteps") or [])[-5:],
        "next_hint": record.get("nextHint") or "",
    }


def register_goals(ctx) -> None:
    """Register Goal mode MCP tools on the PluginContext."""
    from mcp.types import ToolAnnotations
    from .permission_scope import Scope

    mcp = ctx.mcp
    state = Path(ctx.state)

    def resolve(resolver, _cid, action, _arguments):
        project, _, checkout = resolver.projects.select(None, None)
        perms = ("read",) if action == "goal_status" else ("write",)
        return Scope(project, perms, [str(checkout)], f"{action} · goal")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def goal_start(
        objective: str,
        acceptance_criteria: str = "",
    ) -> dict:
        """Start a persistent /goal task with objective and newline-separated acceptance criteria (no artificial turn cap)."""
        return start_goal(state, objective, criteria=acceptance_criteria)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def goal_status() -> dict:
        """Read the current Goal progress, completed steps, turn count, and acceptance criteria."""
        record = get_active_goal(state)
        return {"hasGoal": record is not None, "goal": record}

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def goal_update(
        completed_step: str = "",
        next_hint: str = "",
        status: str = "",
    ) -> dict:
        """Record a completed milestone, next-step hint, or status (active/paused/blocked/done) for the current Goal."""
        record = update_goal(
            state,
            completed_step=completed_step or None,
            next_hint=next_hint if next_hint != "" else None,
            status=status or None,
        )
        if record is None:
            return {"hasGoal": False, "goal": None}
        return {"hasGoal": True, "goal": record}

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def goal_finish(summary: str = "") -> dict:
        """Mark the current Goal as done after all acceptance criteria are verified."""
        record = finish_goal(state, summary=summary)
        if record is None:
            return {"hasGoal": False, "goal": None}
        return {"hasGoal": True, "goal": record}

    ctx.register_tools(GOAL_TOOLS, resolve)
