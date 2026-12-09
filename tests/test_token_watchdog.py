from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "token-watchdog" / "scripts" / "watchdog.py"
SPEC = importlib.util.spec_from_file_location("token_watchdog", SCRIPT)
watchdog = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(watchdog)


class TokenWatchdogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.temp_dir.name)
        self.config = watchdog._load_config(None)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def event(self, payload: dict[str, object], adapter: str = "generic") -> dict[str, object]:
        return watchdog.process_event(adapter, payload, self.state_dir, self.config)

    def test_unknown_signals_are_excluded_until_observed(self) -> None:
        result = self.event({"event": "turn_start", "session_id": "s1"})
        self.assertEqual(result["action"], "ok")
        self.assertEqual(result["signals"]["context_length"], None)
        self.assertIn("idle_subagents", result["missing_signals"])
        self.assertEqual(result["score"], 0)

    def test_event_requires_a_session_identifier(self) -> None:
        with self.assertRaises(watchdog.WatchdogError):
            self.event({"event": "turn_start"})

    def test_repeated_reads_are_hashed_and_use_a_ten_tool_ring(self) -> None:
        path = "src/private-config.json"
        for _ in range(4):
            result = self.event(
                {"event": "tool", "session_id": "s1", "tool": "read", "arguments": {"path": path}}
            )

        state_path = watchdog._session_file(self.state_dir, "generic", "s1")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(len(state["tool_reads"]), 4)
        self.assertNotIn(path, state_path.read_text(encoding="utf-8"))
        self.assertEqual(result["signals"]["repeat_reads"], 1)
        self.assertEqual(result["action"], "compact")
        self.assertNotIn("soft ceiling", result["message"])
        self.assertLessEqual(state_path.stat().st_size, watchdog.MAX_STATE_BYTES)

        for index in range(10):
            self.event(
                {
                    "event": "tool",
                    "session_id": "s1",
                    "tool": "read",
                    "arguments": {"path": f"src/file-{index}.py"},
                }
            )
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(len(state["tool_reads"]), watchdog.MAX_READ_EVENTS)

    def test_antigravity_only_injects_a_deduplicated_reminder(self) -> None:
        watchdog.store_usage("antigravity", "a1", self.state_dir, 150, 200)
        event = {"conversationId": "a1", "hookEventName": "PreInvocation", "invocationNum": 0}
        first = self.event(event, "antigravity")
        second = self.event({**event, "invocationNum": 1}, "antigravity")
        self.assertEqual(first["action"], "compact")
        self.assertTrue(first["notified"])
        self.assertIn("injectSteps", first["hook_output"])
        self.assertFalse(second["notified"])
        self.assertEqual(second["hook_output"], {})

    def test_claude_hooks_track_compaction_and_idle_teammates(self) -> None:
        self.event(
            {"session_id": "c1", "hook_event_name": "UserPromptSubmit"},
            "claude-code",
        )
        self.event(
            {"session_id": "c1", "hook_event_name": "TeammateIdle", "teammate_id": "worker-a"},
            "claude-code",
        )
        self.event({"session_id": "c1", "hook_event_name": "PostCompact"}, "claude-code")
        state_path = watchdog._session_file(self.state_dir, "claude-code", "c1")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["turn"], state["last_compact_turn"])
        self.assertEqual(len(state["idle_agents"]), 1)
        self.assertTrue(state["tracks_compaction"])

    def test_claude_prompt_hook_emits_documented_context_field(self) -> None:
        watchdog.store_usage("claude-code", "c2", self.state_dir, 150, 200)
        result = self.event(
            {"session_id": "c2", "hook_event_name": "UserPromptSubmit"},
            "claude-code",
        )
        output = result["hook_output"]
        self.assertEqual(output["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("compact", output["hookSpecificOutput"]["additionalContext"])

    def test_claude_post_tool_hook_displays_and_injects_warning(self) -> None:
        self.config["thresholds"]["nudge"] = 30
        watchdog.store_usage("claude-code", "c3", self.state_dir, 80, 100)
        result = self.event(
            {"session_id": "c3", "hook_event_name": "PostToolUse"},
            "claude-code",
        )
        output = result["hook_output"]
        self.assertIn("recommend compaction", output["systemMessage"])
        self.assertEqual(output["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertEqual(
            output["hookSpecificOutput"]["additionalContext"],
            output["systemMessage"],
        )

    def test_context_only_nudges_before_forty_percent_of_window(self) -> None:
        watchdog.store_usage("generic", "early", self.state_dir, 75, 200)
        result = self.event({"event": "turn_start", "session_id": "early"})
        self.assertEqual(result["score"], 50)
        self.assertEqual(result["action"], "nudge")

    def test_stale_usage_is_reported_and_excluded(self) -> None:
        watchdog.store_usage("generic", "stale", self.state_dir, 90, 100)
        state_path = watchdog._session_file(self.state_dir, "generic", "stale")
        with watchdog._state_lock(state_path):
            state = watchdog._load_state(state_path, "generic")
            state["context_updated_at"] -= self.config["usage_max_age_seconds"] + 1
            watchdog._save_state(state_path, state)

        result = self.event({"event": "turn_start", "session_id": "stale"})
        self.assertIsNone(result["signals"]["context_length"])
        self.assertIn("context_length", result["stale_signals"])
        self.assertIn("context_length", result["missing_signals"])

    def test_hard_stop_is_only_a_recommendation_for_supported_agents(self) -> None:
        watchdog.store_usage("generic", "hard-stop", self.state_dir, 150, 200)
        results = []
        for agent_id in ("a", "b", "c"):
            results.append(
                self.event({"event": "agent_idle", "session_id": "hard-stop", "agent_id": agent_id})
            )
        result = results[-1]
        self.assertEqual(result["action"], "hard_stop")
        self.assertTrue(
            any("if this harness supports it" in item["message"] for item in results)
        )

    def test_compaction_invalidates_cached_context_until_refreshed(self) -> None:
        watchdog.store_usage("generic", "compact", self.state_dir, 90, 100)
        result = self.event({"event": "compact", "session_id": "compact"})
        self.assertIsNone(result["signals"]["context_length"])
        self.assertEqual(result["stale_signals"], [])

    def test_concurrent_events_preserve_bounded_state(self) -> None:
        events = [
            {
                "event": "tool",
                "session_id": "parallel",
                "tool": "read",
                "arguments": {"path": f"src/{index}.py"},
            }
            for index in range(12)
        ]
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda item: self.event(item), events))
        state_path = watchdog._session_file(self.state_dir, "generic", "parallel")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(len(state["tool_reads"]), watchdog.MAX_READ_EVENTS)
        self.assertLessEqual(state_path.stat().st_size, watchdog.MAX_STATE_BYTES)
        self.assertEqual(len(state_path.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()), 12)

    def test_usage_poll_requires_https_or_loopback_and_valid_response(self) -> None:
        with self.assertRaises(watchdog.WatchdogError):
            watchdog.poll_usage("http://example.com/usage", 0.5)
        with self.assertRaises(watchdog.WatchdogError):
            watchdog.poll_usage("https://usage.example/metrics?token=secret", 0.5)

        class FakeResponse:
            status = 200

            def __enter__(self) -> FakeResponse:
                return self

            def __exit__(self, *_: object) -> None:
                return None

            def read(self, _limit: int) -> bytes:
                return b'{"used_tokens":40,"context_window":100}'

        with patch.object(watchdog, "urlopen", return_value=FakeResponse()):
            self.assertEqual(watchdog.poll_usage("https://usage.example/metrics", 0.5), (40, 100))

    def test_config_rejects_unknown_and_non_monotonic_thresholds(self) -> None:
        config_path = self.state_dir / "config.json"
        config_path.write_text('{"nudge_at": 30}', encoding="utf-8")
        with self.assertRaises(watchdog.WatchdogError):
            watchdog._load_config(config_path)
        config_path.write_text(
            '{"thresholds":{"nudge":80,"compact":70,"hard_stop":90}}',
            encoding="utf-8",
        )
        with self.assertRaises(watchdog.WatchdogError):
            watchdog._load_config(config_path)

    def test_bundled_default_config_matches_engine_defaults(self) -> None:
        assets = SCRIPT.parents[1] / "assets"
        config_path = assets / "default-config.json"
        self.assertEqual(watchdog._load_config(config_path), self.config)
        for example in assets.glob("*.json"):
            with self.subTest(example=example.name):
                self.assertIsInstance(json.loads(example.read_text(encoding="utf-8")), dict)

    def test_cli_emits_generic_result_and_antigravity_permission_passthrough(self) -> None:
        generic = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "event",
                "--adapter",
                "generic",
                "--state-dir",
                str(self.state_dir),
            ],
            input='{"event":"turn_start","session_id":"cli"}',
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(generic.returncode, 0, generic.stderr)
        self.assertEqual(json.loads(generic.stdout)["action"], "ok")

        antigravity = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "event",
                "--adapter",
                "antigravity",
                "--state-dir",
                str(self.state_dir),
                "--pre-tool-fail-open",
            ],
            input="not-json",
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(antigravity.returncode, 0)
        self.assertIn("invalid JSON", antigravity.stderr)
        self.assertEqual(json.loads(antigravity.stdout), {"decision": "allow"})


if __name__ == "__main__":
    unittest.main()
