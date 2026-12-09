---
name: token-watchdog
description: Monitor coding-agent sessions for context growth, repeated file reads, idle agents, and stale compaction; install the harness hooks and configure early nudges.
---

# Token Watchdog

Use the bundled `scripts/watchdog.py` as the local scoring engine behind a coding agent's hook system. The skill alone does not run continuously: install a supported hook adapter to send session events to the script.

## What it monitors

- Context utilization from an optional normalized usage endpoint.
- File reads and repeated reads in the last ten tool calls. Only hashed file identifiers are stored.
- Turns since compaction when the harness exposes compaction events.
- Idle sub-agents when the harness exposes lifecycle or idle events.

The score uses configurable weights and thresholds. Unavailable or stale signals stay unknown and are excluded from the weighted average; they are never treated as zero. Session state is stored per hashed session ID under the user's local state directory, written atomically, and kept under 1 KiB. A separate bounded log records scores and signals, not prompts, paths, or tool output.

## Install a hook adapter

The default runtime uses only Python's standard library. Merge the relevant example into the harness's existing hook configuration; do not replace the user's configuration. Replace `<WATCHDOG_SCRIPT>` with the absolute path to the installed `scripts/watchdog.py` and `<WATCHDOG_CONFIG>` with the absolute path to the copied `default-config.json`. Keep hook timeouts short. Event processing is local-only and does not fetch usage endpoints.

For Antigravity, the App's workspace and user hook files are `.agents/hooks.json` and `~/.gemini/config/hooks.json`; follow the [hooks guide](https://antigravity.google/docs/hooks) for other surfaces. For Claude Code, merge the example into `.claude/settings.json` or `~/.claude/settings.json` as appropriate.
The Claude Code example uses the `onFailure` hook option, which requires Claude Code v2.1.295 or later.

- [Antigravity hook example](assets/antigravity-hooks.json): records every tool call and injects a deduplicated reminder before model invocations.
- [Claude Code hook example](assets/claude-code-settings.json): records tool calls and sub-agent lifecycle events, tracks compaction, and displays a warning after a tool call while adding context for Claude.

These are adapters, not universal hook configurations. For another harness, map its hook JSON input to the generic event schema and translate the result to that harness's documented output protocol. Never assume that printing text to stdout injects a message.

Example generic event:

```json
{"event":"tool","session_id":"session-1","tool":"read","arguments":{"path":"src/config.py"}}
```

Every generic event requires `session_id`. Other supported forms are `turn_start`, `usage` with integer `used_tokens` and `context_window`, `compact`, and `agent_start`, `agent_idle`, `agent_activity`, or `agent_stop` with `agent_id`. Tool events may contain any tool name; recognized read names are `read`, `read_file`, `readfile`, and `view_file`.

Pipe hook input to the engine. For example:

```text
python "<WATCHDOG_SCRIPT>" event --adapter generic --state-dir "<USER_STATE_DIR>" --config "<CONFIG_JSON>"
```

The generic adapter prints a JSON result with `score`, `action`, `signals`, `missing_signals`, and `message`. Harness adapters instead print only their documented hook response. If the engine reports `compact` or `hard_stop`, that is a recommendation unless the adapter has a verified supported control for that operation.

## Configure scoring

Copy [the default configuration](assets/default-config.json) and adjust weights and thresholds for the harness and team's workflow. The default score thresholds are 50 for `nudge`, 70 for `compact`, and 90 for `hard_stop`. Context is normalized against `soft_context_ceiling` (default 75% of the reported context window). A context ceiling crossing recommends compaction even if other signals are unavailable.

To supply context usage, configure a separate poller for an endpoint that returns:

```json
{"used_tokens":42000,"context_window":200000}
```

Run this separately from hooks (for example, on a scheduler) so a network delay cannot block a tool call:

```text
python "<WATCHDOG_SCRIPT>" poll --adapter <antigravity|claude-code|generic> --session-id "<SESSION_ID>" --usage-url "<HTTPS_OR_LOCAL_URL>"
```

Non-local endpoints must use HTTPS. The request has a 0.5-second default timeout (maximum 2 seconds); endpoint failures are reported and do not overwrite the last successful sample. The poll command rejects credentials, query parameters, and fragments in URLs; use a trusted local proxy if the upstream requires authentication. No universal agent usage endpoint is assumed. If the harness does not expose a stable endpoint, leave context usage unknown and rely on the other available signals.

## Action limits

- **Nudge:** send a short reminder once when the action tier rises; do not repeat it on every hook call. The Claude Code adapter displays it through `systemMessage` after a tool call and adds it to Claude's context; visibility depends on the harness for other adapters.
- **Compact:** recommend compaction at the configured ceiling or score threshold. A hook cannot invoke a slash command unless the harness documents a control API.
- **Hard stop:** recommend parking idle agents only when detected. Do not kill processes, abort the parent session, or claim to stop a sub-agent unless a harness-specific adapter has a documented targeted control.

Antigravity's documented hook payload does not provide sub-agent lifecycle or token counts. Claude Code exposes more lifecycle and compaction events, but the bundled adapter still does not terminate active sub-agents or force compaction. These signals and actions remain unavailable rather than being guessed.

## Verify

Run the bundled tests from the repository root:

```text
python -m unittest discover -s tests -p test_token_watchdog.py -v
```

Then trigger a harmless read in a configured harness. Confirm that the state file is under 1 KiB, contains no raw paths or conversation text, the event hook returns promptly, and a reminder appears only when a threshold is crossed.
