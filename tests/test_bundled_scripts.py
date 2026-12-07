from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class BundledScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def run_script(self, relative_script: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(REPOSITORY_ROOT / relative_script), *args],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_contrast_scanner_accepts_and_rejects_token_pairs(self) -> None:
        css = self.temp_path / "tokens.css"
        script = "skills/a11y-audit/scripts/check_contrast.py"

        css.write_text(
            ":root { --text-primary: #000000; --surface-primary: #ffffff; }",
            encoding="utf-8",
        )
        passing = self.run_script(script, str(css))
        self.assertEqual(passing.returncode, 0, passing.stdout + passing.stderr)

        css.write_text(
            ":root { --text-primary: #777777; --surface-primary: #888888; }",
            encoding="utf-8",
        )
        failing = self.run_script(script, str(css))
        self.assertEqual(failing.returncode, 1)
        self.assertIn("below 4.5:1", failing.stdout)

    def test_legal_scanner_reports_remote_google_fonts(self) -> None:
        source = self.temp_path / "app.ts"
        source.write_text(
            'const fontUrl = "https://fonts.googleapis.com/css?family=Example";\n',
            encoding="utf-8",
        )
        result = self.run_script(
            "skills/legal-compliance/scripts/scan_legal_hygiene.py",
            str(source),
            "--json",
        )
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertEqual(report["findings"][0]["rule"], "RemoteGoogleFonts")

    def test_unslop_scanner_ignores_code_and_flags_prose(self) -> None:
        markdown = self.temp_path / "copy.md"
        script = "skills/unslop/scripts/check_unslop.py"

        markdown.write_text("Use `crucial` as a variable name.\n", encoding="utf-8")
        passing = self.run_script(script, str(markdown))
        self.assertEqual(passing.returncode, 0, passing.stdout + passing.stderr)

        markdown.write_text("This is crucial.\n", encoding="utf-8")
        failing = self.run_script(script, str(markdown))
        self.assertEqual(failing.returncode, 1)
        self.assertIn("AI vocabulary", failing.stdout)

    def test_rust_style_auditor_flags_unsafe_without_safety_comment(self) -> None:
        source = self.temp_path / "lib.rs"
        source.write_text("pub fn read() { unsafe { do_work(); } }\n", encoding="utf-8")
        result = self.run_script(
            "skills/google-rust-style/scripts/audit_google_style.py",
            str(source),
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unsafe-Safety-Comment", result.stdout)


if __name__ == "__main__":
    unittest.main()
