#!/usr/bin/env python3
"""Low-overhead, hook-driven context watchdog for coding-agent harnesses."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

MAX_EVENT_BYTES = 256 * 1024
MAX_STATE_BYTES = 1024
MAX_LOG_BYTES = 64 * 1024
MAX_READ_EVENTS = 10
MAX_IDLE_AGENTS = 8
DEFAULTS: dict[str, Any] = {
    "soft_context_ceiling": 0.75,
    "thresholds": {"nudge": 50, "compact": 70, "hard_stop": 90},
    "weights": {
        "context_length": 0.35,
        "files_read_burst": 0.25,
        "repeat_reads": 0.20,
        "idle_subagents": 0.10,
        "turns_since_compact": 0.10,
    },
    "max_files_per_window": 8,
    "max_repeat_reads": 3,
    "max_idle_subagents": 3,
    "max_turns_without_compact": 40,
    "usage_max_age_seconds": 60,
}


class WatchdogError(Exception):
    pass


def _state_root(value: str | None) -> Path:
    if value:
        return Path(value).expanduser()
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA")
        if not root:
            raise WatchdogError("LOCALAPPDATA is not set; pass --state-dir explicitly")
        return Path(root) / "token-watchdog"
    root = os.environ.get("XDG_STATE_HOME")
    return Path(root).expanduser() / "token-watchdog" if root else Path.home() / ".local" / "state" / "token-watchdog"


def _session_file(state_dir: Path, adapter: str, session_id: str) -> Path:
    key = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:20]
    return state_dir / f"{adapter}-{key}.json"


def _hash_identifier(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def _default_state(adapter: str) -> dict[str, Any]:
    return {
        "version": 1,
        "turn": 0,
        "last_compact_turn": 0,
        "tracks_compaction": adapter == "claude-code",
        "context_tokens": None,
        "context_limit": None,
        "context_updated_at": None,
        "tool_reads": [],
        "idle_agents": [],
        "tracks_agents": False,
        "notified_action": "ok",
    }


@contextmanager
def _state_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(path.suffix + ".lock")
    with lock_path.open("a+b") as lock_file:
        deadline = time.monotonic() + 0.1
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        raise WatchdogError(f"timed out waiting for state lock: {path}") from exc
                    time.sleep(0.005)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            while True:
                try:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError as exc:
                    if time.monotonic() >= deadline:
                        raise WatchdogError(f"timed out waiting for state lock: {path}") from exc
                    time.sleep(0.005)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _load_state(path: Path, adapter: str) -> dict[str, Any]:
    if not path.exists():
        return _default_state(adapter)
    if path.stat().st_size > MAX_STATE_BYTES:
        raise WatchdogError(f"state file exceeds {MAX_STATE_BYTES} bytes: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WatchdogError(f"cannot read state file {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != 1:
        raise WatchdogError(f"unsupported or invalid state file: {path}")
    required = {
        "turn",
        "last_compact_turn",
        "tracks_compaction",
        "context_tokens",
        "context_limit",
        "context_updated_at",
        "tool_reads",
        "idle_agents",
        "tracks_agents",
        "notified_action",
    }
    if not required.issubset(data):
        raise WatchdogError(f"state file is missing required fields: {path}")
    if (
        type(data["turn"]) is not int
        or type(data["last_compact_turn"]) is not int
        or not isinstance(data["tool_reads"], list)
        or not isinstance(data["idle_agents"], list)
        or not isinstance(data["tracks_compaction"], bool)
        or not isinstance(data["tracks_agents"], bool)
        or (data["context_tokens"] is not None and type(data["context_tokens"]) is not int)
        or (data["context_limit"] is not None and type(data["context_limit"]) is not int)
        or (data["context_updated_at"] is not None and type(data["context_updated_at"]) is not int)
        or any(
            not isinstance(item, list)
            or len(item) != 2
            or (item[0] is not None and not isinstance(item[0], str))
            or type(item[1]) is not int
            for item in data["tool_reads"]
        )
        or any(not isinstance(item, str) for item in data["idle_agents"])
        or not isinstance(data["notified_action"], str)
    ):
        raise WatchdogError(f"state file contains invalid field types: {path}")
    return data


def _save_state(path: Path, state: dict[str, Any]) -> None:
    encoded = json.dumps(state, separators=(",", ":"), sort_keys=True).encode("utf-8")
    while len(encoded) > MAX_STATE_BYTES and state["tool_reads"]:
        state["tool_reads"].pop(0)
        encoded = json.dumps(state, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(encoded) > MAX_STATE_BYTES:
        raise WatchdogError(f"state exceeds {MAX_STATE_BYTES} bytes")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=path.name + ".", delete=False
        ) as temporary:
            temporary.write(encoded)
            temporary_path = Path(temporary.name)
        os.replace(temporary_path, path)
        if os.name != "nt":
            path.chmod(0o600)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def _load_config(path: Path | None) -> dict[str, Any]:
    config = json.loads(json.dumps(DEFAULTS))
    if path:
        try:
            supplied = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise WatchdogError(f"cannot read configuration {path}: {exc}") from exc
        if not isinstance(supplied, dict):
            raise WatchdogError("configuration must be a JSON object")
        for key in ("thresholds", "weights"):
            if key in supplied:
                if not isinstance(supplied[key], dict):
                    raise WatchdogError(f"{key} must be a JSON object")
                if set(supplied[key]) - set(DEFAULTS[key]):
                    raise WatchdogError(f"unknown {key} keys: {', '.join(sorted(set(supplied[key]) - set(DEFAULTS[key])))}")
                config[key].update(supplied[key])
        config.update({key: value for key, value in supplied.items() if key not in ("thresholds", "weights")})
        unknown = set(supplied) - set(DEFAULTS)
        if unknown:
            raise WatchdogError(f"unknown configuration keys: {', '.join(sorted(unknown))}")

    ceiling = config["soft_context_ceiling"]
    if type(ceiling) not in (int, float) or not math.isfinite(ceiling) or not 0 < ceiling <= 1:
        raise WatchdogError("soft_context_ceiling must be greater than 0 and at most 1")
    thresholds = config["thresholds"]
    if not all(
        type(thresholds.get(key)) in (int, float)
        and math.isfinite(thresholds[key])
        for key in ("nudge", "compact", "hard_stop")
    ):
        raise WatchdogError("thresholds must define numeric nudge, compact, and hard_stop values")
    if not 0 <= thresholds["nudge"] < thresholds["compact"] < thresholds["hard_stop"] <= 100:
        raise WatchdogError("thresholds must increase from nudge to compact to hard_stop (max 100)")
    weights = config["weights"]
    if set(weights) != set(DEFAULTS["weights"]) or any(
        type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in weights.values()
    ):
        raise WatchdogError("weights must contain the five known signal names with non-negative values")
    if sum(weights.values()) <= 0:
        raise WatchdogError("at least one signal weight must be positive")
    for key in (
        "max_files_per_window",
        "max_repeat_reads",
        "max_idle_subagents",
        "max_turns_without_compact",
        "usage_max_age_seconds",
    ):
        if type(config[key]) is not int or config[key] < 1:
            raise WatchdogError(f"{key} must be a positive integer")
    return config


def _event_name(adapter: str, event: dict[str, Any]) -> str:
    if adapter == "claude-code":
        return str(event.get("hook_event_name", ""))
    if adapter == "antigravity":
        return str(event.get("hookEventName", ""))
    return str(event.get("event", ""))


def _session_id(adapter: str, event: dict[str, Any]) -> str:
    keys = ("conversationId", "conversation_id") if adapter == "antigravity" else ("session_id", "sessionId")
    if adapter == "generic":
        keys = ("session_id", "sessionId")
    for key in keys:
        value = event.get(key)
        if isinstance(value, str) and value:
            return value
    raise WatchdogError(f"{adapter} hook event is missing its session identifier")


def _tool_read(adapter: str, event: dict[str, Any]) -> tuple[bool, str | None]:
    if adapter == "antigravity":
        call = event.get("toolCall") or {}
        if not isinstance(call, dict):
            raise WatchdogError("Antigravity toolCall must be an object")
        tool_name = str(call.get("name", "")).lower()
        args = call.get("args") or {}
        read_names = {"read_file", "readfile", "view_file"}
        path_names = ("Path", "path", "file_path")
    elif adapter == "claude-code":
        tool_name = str(event.get("tool_name", "")).lower()
        args = event.get("tool_input") or {}
        read_names = {"read", "readfile", "notebookread", "read_file", "view"}
        path_names = ("file_path", "path", "filePath")
    else:
        tool_name = str(event.get("tool", "")).lower()
        args = event.get("arguments") or {}
        read_names = {"read", "read_file", "readfile", "view_file"}
        path_names = ("path", "file_path", "file")
    if tool_name not in read_names or not isinstance(args, dict):
        return False, None
    for key in path_names:
        value = args.get(key)
        if isinstance(value, str) and value:
            cwd = event.get("cwd")
            normalized = os.path.normcase(os.path.normpath(value))
            if isinstance(cwd, str) and cwd and not os.path.isabs(normalized):
                normalized = os.path.normcase(os.path.normpath(os.path.join(cwd, normalized)))
            return True, _hash_identifier(normalized)
    return True, None


def _current_turn(adapter: str, event: dict[str, Any], state: dict[str, Any]) -> None:
    if adapter == "claude-code" and _event_name(adapter, event) == "UserPromptSubmit":
        state["turn"] += 1
    elif adapter == "antigravity":
        invocation = event.get("invocationNum")
        if isinstance(invocation, int) and invocation >= 0:
            state["turn"] = max(state["turn"], invocation + 1)
    elif adapter == "generic" and event.get("event") == "turn_start":
        state["turn"] += 1


def _update_state(state: dict[str, Any], adapter: str, event: dict[str, Any]) -> None:
    name = _event_name(adapter, event)
    _current_turn(adapter, event, state)

    is_pre_tool = (
        (adapter == "antigravity" and name == "PreToolUse")
        or (adapter == "claude-code" and name == "PreToolUse")
        or (adapter == "generic" and name == "tool")
    )
    if is_pre_tool:
        is_read, path_hash = _tool_read(adapter, event)
        state["tool_reads"].append([path_hash if is_read else None, state["turn"]])
        state["tool_reads"] = state["tool_reads"][-MAX_READ_EVENTS:]

    if adapter == "claude-code":
        if name == "PostCompact":
            state["last_compact_turn"] = state["turn"]
            state["context_tokens"] = None
            state["context_limit"] = None
            state["context_updated_at"] = None
        if name in ("SubagentStart", "SubagentStop", "TeammateIdle"):
            agent_id = str(event.get("agent_id") or event.get("teammate_id") or event.get("agent_type") or "")
            if agent_id:
                state["tracks_agents"] = True
                agent_key = _hash_identifier(agent_id)
                agents = set(state["idle_agents"])
                if name == "TeammateIdle":
                    agents.add(agent_key)
                else:
                    agents.discard(agent_key)
                state["idle_agents"] = sorted(agents)[:MAX_IDLE_AGENTS]
    elif adapter == "generic":
        kind = event.get("event")
        if kind == "compact":
            state["tracks_compaction"] = True
            state["last_compact_turn"] = state["turn"]
            state["context_tokens"] = None
            state["context_limit"] = None
            state["context_updated_at"] = None
        if kind in ("agent_start", "agent_idle", "agent_activity", "agent_stop"):
            agent_id = str(event.get("agent_id", ""))
            if agent_id:
                state["tracks_agents"] = True
                agent_key = _hash_identifier(agent_id)
                agents = set(state["idle_agents"])
                if kind == "agent_idle":
                    agents.add(agent_key)
                else:
                    agents.discard(agent_key)
                state["idle_agents"] = sorted(agents)[:MAX_IDLE_AGENTS]

    usage: Any = event.get("usage")
    if adapter == "generic" and event.get("event") == "usage":
        usage = event
    if isinstance(usage, dict):
        used = usage.get("used_tokens", usage.get("context_tokens"))
        limit = usage.get("context_window", usage.get("context_limit"))
        if type(used) is int and type(limit) is int and limit > 0 and 0 <= used <= limit:
            state["context_tokens"] = used
            state["context_limit"] = limit
            state["context_updated_at"] = int(time.time())


def _signals(
    state: dict[str, Any], config: dict[str, Any], now: int | None = None
) -> tuple[dict[str, float | None], list[str]]:
    tokens = state.get("context_tokens")
    limit = state.get("context_limit")
    updated_at = state.get("context_updated_at")
    now = int(time.time()) if now is None else now
    context_stale = tokens is not None and (
        not isinstance(updated_at, int) or now - updated_at > config["usage_max_age_seconds"]
    )
    context_fraction = tokens / limit if isinstance(tokens, int) and isinstance(limit, int) and limit else None
    if context_stale:
        context_fraction = None
    reads = [item[0] for item in state["tool_reads"] if isinstance(item, list) and item[0]]
    read_counts: dict[str, int] = {}
    for read_hash in reads:
        read_counts[read_hash] = read_counts.get(read_hash, 0) + 1
    signals = {
        "context_length": min(context_fraction / config["soft_context_ceiling"], 1.0)
        if context_fraction is not None
        else None,
        "files_read_burst": min(len(reads) / config["max_files_per_window"], 1.0) if reads else None,
        "repeat_reads": min(max(read_counts.values()) / config["max_repeat_reads"], 1.0)
        if read_counts
        else None,
        "idle_subagents": min(len(state["idle_agents"]) / config["max_idle_subagents"], 1.0)
        if state["tracks_agents"]
        else None,
        "turns_since_compact": min(
            max(state["turn"] - state["last_compact_turn"], 0) / config["max_turns_without_compact"],
            1.0,
        )
        if state["tracks_compaction"]
        else None,
    }
    stale = ["context_length"] if context_stale else []
    return signals, stale


def _score(signals: dict[str, float | None], weights: dict[str, float]) -> float:
    known = [(signals[key], weight) for key, weight in weights.items() if signals[key] is not None and weight > 0]
    total_weight = sum(weight for _, weight in known)
    if total_weight == 0:
        return 0.0
    return 100 * sum(float(value) * weight for value, weight in known) / total_weight


def _action(
    total: float,
    signals: dict[str, float | None],
    state: dict[str, Any],
    config: dict[str, Any],
) -> str:
    thresholds = config["thresholds"]
    if total >= thresholds["hard_stop"] and state["idle_agents"]:
        return "hard_stop"
    context = signals["context_length"]
    if (context is not None and context >= 1) or total >= thresholds["compact"]:
        return "compact"
    if total >= thresholds["nudge"]:
        return "nudge"
    return "ok"


def _message(
    action: str,
    score: float,
    state: dict[str, Any],
    signals: dict[str, float | None],
) -> str:
    if action == "nudge":
        return (
            f"Token watchdog nudge: tell the user context-risk score {score:.0f}/100; "
            "consider summarizing or narrowing the next step."
        )
    if action == "compact":
        if signals["context_length"] is not None and signals["context_length"] >= 1:
            return "Token watchdog: tell the user the context soft ceiling is reached and recommend compaction."
        return f"Token watchdog: tell the user context-risk score {score:.0f}/100; recommend compaction."
    if action == "hard_stop":
        return (
            f"Token watchdog: tell the user context-risk score {score:.0f}/100 with "
            f"{len(state['idle_agents'])} idle sub-agent(s); stop or park them only if this harness supports it."
        )
    return ""


def _can_notify(adapter: str, name: str) -> bool:
    if adapter == "antigravity":
        return name in ("SessionStart", "PreInvocation", "PostInvocation")
    if adapter == "claude-code":
        return name in ("PostToolUse", "UserPromptSubmit")
    return True


def _hook_output(adapter: str, name: str, message: str) -> dict[str, Any]:
    if adapter == "antigravity":
        if name == "PreToolUse":
            return {"decision": "allow"}
        if message and _can_notify(adapter, name):
            return {
                "injectSteps": [
                    {"systemMessage": {"systemMessage": message, "metadata": {"source": "token-watchdog"}}}
                ]
            }
        return {}
    if adapter == "claude-code":
        if message and _can_notify(adapter, name):
            output = {
                "hookSpecificOutput": {
                    "hookEventName": name,
                    "additionalContext": message,
                }
            }
            if name == "PostToolUse":
                output["systemMessage"] = message
            return output
        return {}
    return {}


def _append_log(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, separators=(",", ":"), sort_keys=True) + "\n"
    with path.open("a", encoding="utf-8") as log_file:
        log_file.write(line)
    if os.name != "nt":
        path.chmod(0o600)
    if path.stat().st_size > MAX_LOG_BYTES:
        data = path.read_bytes()[-(MAX_LOG_BYTES // 2) :]
        first_newline = data.find(b"\n")
        path.write_bytes(data[first_newline + 1 :] if first_newline >= 0 else data)


def process_event(adapter: str, event: dict[str, Any], state_dir: Path, config: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(event, dict):
        raise WatchdogError("hook input must be a JSON object")
    session_id = _session_id(adapter, event)
    state_path = _session_file(state_dir, adapter, session_id)
    event_name = _event_name(adapter, event)
    with _state_lock(state_path):
        state = _load_state(state_path, adapter)
        _update_state(state, adapter, event)
        signals, stale = _signals(state, config)
        total = _score(signals, config["weights"])
        action = _action(total, signals, state, config)
        notify = _can_notify(adapter, event_name) and action != "ok" and action != state["notified_action"]
        if notify:
            state["notified_action"] = action
        elif action == "ok":
            state["notified_action"] = "ok"
        message = _message(action, total, state, signals) if notify else ""
        state["last_action"] = action
        _save_state(state_path, state)
        _append_log(
            state_path.with_suffix(".jsonl"),
            {
                "time": int(time.time()),
                "score": round(total, 1),
                "action": action,
                "signals": {key: None if value is None else round(value, 3) for key, value in signals.items()},
                "stale_signals": stale,
            },
        )
    return {
        "score": round(total, 1),
        "action": action,
        "notified": notify,
        "signals": {key: None if value is None else round(value, 3) for key, value in signals.items()},
        "missing_signals": [key for key, value in signals.items() if value is None],
        "stale_signals": stale,
        "message": message,
        "hook_output": _hook_output(adapter, event_name, message),
    }


def poll_usage(url: str, timeout: float) -> tuple[int, int]:
    parsed = urlsplit(url)
    if (
        parsed.scheme not in ("https", "http")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise WatchdogError("usage URL must be HTTP(S) without credentials, query parameters, or fragments")
    if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise WatchdogError("non-local usage endpoints must use HTTPS")
    if not 0 < timeout <= 2:
        raise WatchdogError("poll timeout must be greater than 0 and at most 2 seconds")
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "token-watchdog/1"})
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise WatchdogError(f"usage endpoint returned HTTP {response.status}")
            payload = response.read(64 * 1024 + 1)
    except (OSError, URLError) as exc:
        raise WatchdogError(f"usage endpoint request failed: {exc}") from exc
    if len(payload) > 64 * 1024:
        raise WatchdogError("usage endpoint response exceeds 64 KiB")
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise WatchdogError(f"usage endpoint returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise WatchdogError("usage endpoint response must be a JSON object")
    used = data.get("used_tokens")
    limit = data.get("context_window")
    if type(used) is not int or type(limit) is not int or not 0 <= used <= limit or limit < 1:
        raise WatchdogError("usage response must contain valid integer used_tokens and context_window fields")
    return used, limit


def store_usage(adapter: str, session_id: str, state_dir: Path, used: int, limit: int) -> None:
    if type(used) is not int or type(limit) is not int or not 0 <= used <= limit or limit < 1:
        raise WatchdogError("usage values must be valid non-negative integer tokens and a positive context window")
    state_path = _session_file(state_dir, adapter, session_id)
    with _state_lock(state_path):
        state = _load_state(state_path, adapter)
        state["context_tokens"] = used
        state["context_limit"] = limit
        state["context_updated_at"] = int(time.time())
        _save_state(state_path, state)


def _read_event() -> dict[str, Any]:
    payload = sys.stdin.buffer.read(MAX_EVENT_BYTES + 1)
    if len(payload) > MAX_EVENT_BYTES:
        raise WatchdogError(f"hook input exceeds {MAX_EVENT_BYTES} bytes")
    try:
        event = json.loads(payload or b"{}")
    except json.JSONDecodeError as exc:
        raise WatchdogError(f"hook input is invalid JSON: {exc}") from exc
    if not isinstance(event, dict):
        raise WatchdogError("hook input must be a JSON object")
    return event


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score context risk from agent hook events.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    event_parser = subparsers.add_parser("event", help="process one hook event from stdin")
    event_parser.add_argument("--adapter", choices=("antigravity", "claude-code", "generic"), required=True)
    event_parser.add_argument("--state-dir")
    event_parser.add_argument("--config", type=Path)
    event_parser.add_argument("--pre-tool-fail-open", action="store_true")
    poll_parser = subparsers.add_parser("poll", help="poll a configured normalized usage endpoint once")
    poll_parser.add_argument("--adapter", choices=("antigravity", "claude-code", "generic"), required=True)
    poll_parser.add_argument("--session-id", required=True)
    poll_parser.add_argument("--usage-url", required=True)
    poll_parser.add_argument("--state-dir")
    poll_parser.add_argument("--timeout", type=float, default=0.5)
    args = parser.parse_args(argv)
    try:
        state_dir = _state_root(args.state_dir)
        if args.command == "event":
            event = _read_event()
            result = process_event(args.adapter, event, state_dir, _load_config(args.config))
            if args.adapter == "generic":
                print(json.dumps({key: value for key, value in result.items() if key != "hook_output"}))
            else:
                print(json.dumps(result["hook_output"], separators=(",", ":")))
            return 0
        used, limit = poll_usage(args.usage_url, args.timeout)
        store_usage(args.adapter, args.session_id, state_dir, used, limit)
        print(json.dumps({"updated": True, "used_tokens": used, "context_window": limit}))
        return 0
    except WatchdogError as exc:
        print(f"token-watchdog: {exc}", file=sys.stderr)
        if args.command == "event" and args.adapter == "antigravity" and args.pre_tool_fail_open:
            print(json.dumps({"decision": "allow"}))
            return 0
        return 2
    except (OSError, ValueError) as exc:
        print(f"token-watchdog: {exc}", file=sys.stderr)
        if args.command == "event" and args.adapter == "antigravity" and args.pre_tool_fail_open:
            print(json.dumps({"decision": "allow"}))
            return 0
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
