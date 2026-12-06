#!/usr/bin/env python3
"""Deterministic scanner for common web app & SaaS legal compliance traps.

Checks for:
  1. Remote Google Fonts (GDPR IP disclosure — LG Munchen I)
  2. Unconsented session replay or tracking pixels (CIPA / ePrivacy)
  3. Marketing/waitlist email senders missing unsubscribe or postal address (CAN-SPAM)
  4. Subscription checkout missing renewal disclosure, consent, or self-serve cancel (CA ARL / ROSCA)
  5. User file uploads / UGC without DMCA takedown plumbing (DMCA 17 U.S.C. 512)
  6. Public signup forms without an age gate or minimum-age check (COPPA / GDPR Art. 8)
  7. Auth/PII apps missing Privacy Policy or Terms of Service links (GDPR / CCPA)
  8. Missing LICENSE or strong-copyleft (GPL/AGPL) dependencies in permissive/proprietary repos

Usage:
    python3 scan_legal_hygiene.py [path ...] [--json] [--strict]

Exit codes:
    0  Zero Blocking findings (and zero Important findings when --strict is set)
    1  One or more gating findings detected
    2  Invalid CLI usage or target path
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import sys

IGNORED_DIRS = {
    ".git",
    "node_modules",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".vercel",
    "target",
    "vendor",
    "__pycache__",
    ".venv",
    "venv",
    "coverage",
    "playwright-report",
    "test-results",
    ".turbo",
}

TEST_DIR_PARTS = {"test", "tests", "__tests__", "fixtures", "mocks", "__mocks__"}
TEST_FILE_RE = re.compile(r"\.(?:test|spec)\.[^.]+$", re.IGNORECASE)

CODE_EXTENSIONS = {
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".sass",
    ".less",
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
    ".ts",
    ".mts",
    ".cts",
    ".tsx",
    ".vue",
    ".svelte",
    ".astro",
    ".py",
    ".rb",
    ".php",
    ".go",
    ".rs",
    ".java",
    ".liquid",
    ".hbs",
    ".ejs",
    ".njk",
    ".erb",
}

DOC_EXTENSIONS = {".md", ".mdx", ".txt"}

MANIFEST_FILENAMES = {"package.json", "Cargo.toml", "pyproject.toml"}
LICENSE_FILENAMES = {
    "LICENSE",
    "LICENSE.md",
    "LICENSE.txt",
    "LICENSE-MIT",
    "LICENSE-APACHE",
    "COPYING",
    "COPYING.md",
    "COPYING.txt",
}

CONSENT_GUARD_RE = re.compile(
    r"(?:consent|hasConsent|optIn|opt_in|cookieConsent|globalPrivacyControl|getConsent)",
    re.IGNORECASE,
)

POSTHOG_RE = re.compile(r"posthog\.init\s*\(")
POSTHOG_REPLAY_OFF_RE = re.compile(r"disable_session_recording\s*:\s*true", re.IGNORECASE)
OTHER_REPLAY_OR_PIXEL_RE = re.compile(
    r"(?:Sentry\.replayIntegration\s*\(|new\s+Replay\s*\(|LogRocket\.init\s*\(|FullStory\.(?:init|identify)|clarity\.ms|static\.hotjar\.com|fbq\s*\(\s*['\"]init['\"]|ttq\.load\s*\()",
    re.IGNORECASE,
)
MASK_INPUTS_RE = re.compile(r"maskAllInputs\s*:\s*true", re.IGNORECASE)

GOOGLE_FONTS_RE = re.compile(r"fonts\.(?:googleapis|gstatic)\.com", re.IGNORECASE)

EMAIL_SEND_RE = re.compile(
    r"(?:resend\.emails\.send|sgMail\.send|\.sendMail\s*\(|postmark|SendEmailCommand|nodemailer)",
    re.IGNORECASE,
)
MARKETING_EMAIL_RE = re.compile(
    r"(?:waitlist|newsletter|campaign|broadcast|launch|marketing|promo|digest)",
    re.IGNORECASE,
)
UNSUBSCRIBE_RE = re.compile(r"(?:unsubscribe|list-unsubscribe)", re.IGNORECASE)
POSTAL_ADDRESS_RE = re.compile(
    r"(?:postal|po\s+box|p\.o\.\s*box|street|suite|PHYSICAL_ADDRESS|COMPANY_ADDRESS|MAILING_ADDRESS)",
    re.IGNORECASE,
)

SUBSCRIPTION_RE = re.compile(
    r"(?:mode\s*:\s*['\"]subscription['\"]|mode\s*=\s*['\"]subscription['\"]|stripe\.subscriptions\.create|recurring\s*:\s*\{)",
    re.IGNORECASE,
)
RENEWAL_DISCLOSURE_RE = re.compile(
    r"(?:consent_collection|terms_of_service|auto-?renew|renews\b|cancel\s+anytime|renewal\s+terms)",
    re.IGNORECASE,
)
CANCEL_PORTAL_RE = re.compile(
    r"(?:billing_portal|billingPortal|customer_portal|customerPortal|manage\s+subscription|cancelUrl|cancellation)",
    re.IGNORECASE,
)

UPLOAD_RE = re.compile(
    r"(?:type\s*=\s*['\"]file['\"]|multer\s*\(|uploadAvatar|profilePicture|multipart/form-data|getSignedUrl|putObject|createPresignedPost|el-dropzone)",
    re.IGNORECASE,
)
DMCA_RE = re.compile(r"\bdmca\b", re.IGNORECASE)

SIGNUP_WORD_RE = re.compile(r"(?:sign[-_ ]?up|create\s+account|register)", re.IGNORECASE)
FORM_MARKER_RE = re.compile(r"(?:<form\b|onSubmit|addEventListener\s*\(\s*['\"]submit['\"])", re.IGNORECASE)
CREDENTIAL_FIELD_RE = re.compile(r"(?:\bemail\b|\bpassword\b)", re.IGNORECASE)
AGE_GATE_RE = re.compile(
    r"(?:birth|birthdate|dateOfBirth|date_of_birth|\bdob\b|minAge|min_age|coppa|\bage\b|age-gate|ageGate|\b(?:13|16|18)\b)",
    re.IGNORECASE,
)

PRIVACY_RE = re.compile(r"\bprivacy(?:-policy)?\b", re.IGNORECASE)
TERMS_RE = re.compile(r"\bterms(?:-of-service|-of-use)?\b", re.IGNORECASE)

GPL_RE = re.compile(r"\b(?:A?GPL(?:-[0-9.+a-zA-Z-]+)?)\b", re.IGNORECASE)
PERMISSIVE_OR_PROPRIETARY_RE = re.compile(
    r"\b(?:MIT|Apache-?2\.0|BSD|ISC|MPL-2\.0|UNLICENSED|PROPRIETARY|SEE\s+LICENSE)\b",
    re.IGNORECASE,
)


@dataclass
class Finding:
    file: str
    line: int
    rule: str
    severity: str
    statute: str
    message: str
    snippet: str


def is_ignored_test_file(path: Path, scan_root: Path) -> bool:
    try:
        rel_parts = path.relative_to(scan_root).parts[:-1]
    except ValueError:
        rel_parts = path.parts[:-1]
    if any(part.lower() in TEST_DIR_PARTS for part in rel_parts):
        return True
    return bool(TEST_FILE_RE.search(path.name))


def read_text_safe(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def collect_targets(raw_paths: list[str]) -> tuple[list[tuple[Path, Path, bool]], list[Path]]:
    """Return ([(file_path, base_root, is_explicit)], manifest_dirs)."""
    files: list[tuple[Path, Path, bool]] = []
    manifest_roots: list[Path] = []
    seen_files: set[Path] = set()
    seen_roots: set[Path] = set()

    for raw in raw_paths:
        target = Path(raw).resolve()
        if not target.exists():
            raise FileNotFoundError(str(target))
        if target.is_file():
            if target not in seen_files:
                seen_files.add(target)
                files.append((target, target.parent, True))
            continue

        if target not in seen_roots:
            seen_roots.add(target)
            manifest_roots.append(target)

        for root, dirs, filenames in os.walk(target):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS and not d.startswith("."))
            root_path = Path(root)
            for fname in sorted(filenames):
                fpath = root_path / fname
                if is_ignored_test_file(fpath, target):
                    continue
                if fpath.suffix.lower() in (CODE_EXTENSIONS | DOC_EXTENSIONS) or fname in MANIFEST_FILENAMES or fname == "package-lock.json":
                    if fpath not in seen_files:
                        seen_files.add(fpath)
                        files.append((fpath, target, False))

    return files, manifest_roots


def scan_paths(raw_paths: list[str]) -> dict:
    file_entries, manifest_roots = collect_targets(raw_paths)

    repo_texts: dict[Path, str] = {}
    repo_code_texts: dict[Path, list[str]] = {}
    repo_lines: dict[Path, list[str]] = {}
    repo_paths_by_root: dict[Path, list[Path]] = {}

    for fpath, root, _ in file_entries:
        text = read_text_safe(fpath)
        if text is None:
            continue
        repo_texts[fpath] = text
        repo_lines[fpath] = text.splitlines()
        repo_paths_by_root.setdefault(root, []).append(fpath)
        if fpath.suffix.lower() in CODE_EXTENSIONS:
            repo_code_texts[fpath] = repo_lines[fpath]

    # Build repo-wide context signals per root
    has_dmca: dict[Path, bool] = {}
    has_privacy: dict[Path, bool] = {}
    has_terms: dict[Path, bool] = {}
    has_repo_unsubscribe: dict[Path, bool] = {}
    has_repo_postal: dict[Path, bool] = {}
    has_repo_renewal_disclosure: dict[Path, bool] = {}
    has_repo_cancel_portal: dict[Path, bool] = {}
    has_auth_or_pii: dict[Path, tuple[Path, int, str] | None] = {}

    for root, root_files in repo_paths_by_root.items():
        all_texts_joined = []
        email_layout_texts = []
        checkout_ui_texts = []
        for fpath in root_files:
            rel_str = str(fpath.relative_to(root) if fpath != root else fpath.name).lower()
            txt = repo_texts[fpath]
            all_texts_joined.append(rel_str + "\n" + txt)
            if any(k in rel_str for k in ("email", "mail", "newsletter", "waitlist", "footer", "template")):
                email_layout_texts.append(txt)
            if any(k in rel_str for k in ("checkout", "billing", "pricing", "subscribe", "subscription", "stripe", "plan")):
                checkout_ui_texts.append(txt)

        combined_all = "\n".join(all_texts_joined)
        combined_email = "\n".join(email_layout_texts)
        combined_checkout = "\n".join(checkout_ui_texts)

        has_dmca[root] = bool(DMCA_RE.search(combined_all))
        has_privacy[root] = bool(PRIVACY_RE.search(combined_all))
        has_terms[root] = bool(TERMS_RE.search(combined_all))
        has_repo_unsubscribe[root] = bool(UNSUBSCRIBE_RE.search(combined_email))
        has_repo_postal[root] = bool(POSTAL_ADDRESS_RE.search(combined_email))
        has_repo_renewal_disclosure[root] = bool(RENEWAL_DISCLOSURE_RE.search(combined_checkout))
        has_repo_cancel_portal[root] = bool(CANCEL_PORTAL_RE.search(combined_checkout))
        has_auth_or_pii[root] = None

    findings: list[Finding] = []
    first_upload_hit: dict[Path, tuple[Path, int, str]] = {}

    for fpath, root, _ in file_entries:
        if fpath not in repo_code_texts:
            continue
        lines = repo_code_texts[fpath]
        text = repo_texts[fpath]
        display_path = str(fpath)

        # 1. Remote Google Fonts (GDPR IP disclosure)
        for idx, line in enumerate(lines, start=1):
            if GOOGLE_FONTS_RE.search(line):
                findings.append(
                    Finding(
                        file=display_path,
                        line=idx,
                        rule="RemoteGoogleFonts",
                        severity="Blocking",
                        statute="GDPR Art. 6 & 82 (LG Munchen I, 3 O 17493/20)",
                        message="Remote Google Fonts request exposes visitor IP addresses without prior consent; self-host .woff2 fonts or use system fonts.",
                        snippet=line.strip()[:160],
                    )
                )

        # 2. Session Replay & Tracking Pixels without consent (CIPA / ePrivacy)
        for idx, line in enumerate(lines, start=1):
            if POSTHOG_RE.search(line):
                window = "\n".join(lines[max(0, idx - 13) : min(len(lines), idx + 25)])
                if not (POSTHOG_REPLAY_OFF_RE.search(window) or CONSENT_GUARD_RE.search(window)):
                    findings.append(
                        Finding(
                            file=display_path,
                            line=idx,
                            rule="SessionReplayOrUnconsentedTracker",
                            severity="Blocking",
                            statute="CIPA (Cal. Penal Code § 631–632) / ePrivacy",
                            message="posthog.init() lacks disable_session_recording: true or an explicit prior consent check nearby.",
                            snippet=line.strip()[:160],
                        )
                    )
            elif OTHER_REPLAY_OR_PIXEL_RE.search(line):
                window = "\n".join(lines[max(0, idx - 13) : min(len(lines), idx + 25)])
                if not CONSENT_GUARD_RE.search(window):
                    extra = " (maskAllInputs does not substitute for prior consent)." if MASK_INPUTS_RE.search(window) else ""
                    findings.append(
                        Finding(
                            file=display_path,
                            line=idx,
                            rule="SessionReplayOrUnconsentedTracker",
                            severity="Blocking",
                            statute="CIPA (Cal. Penal Code § 631–632) / ePrivacy",
                            message=f"Session replay or tracking pixel initialized without an explicit prior consent check{extra}",
                            snippet=line.strip()[:160],
                        )
                    )

        # 3. Marketing / Waitlist Emails missing Unsubscribe or Postal Address (CAN-SPAM)
        email_match = EMAIL_SEND_RE.search(text)
        if email_match and MARKETING_EMAIL_RE.search(text):
            if has_auth_or_pii[root] is None:
                line_no = text[: email_match.start()].count("\n") + 1
                has_auth_or_pii[root] = (fpath, line_no, lines[line_no - 1].strip()[:160])

            missing_parts = []
            if not (UNSUBSCRIBE_RE.search(text) or has_repo_unsubscribe[root]):
                missing_parts.append("unsubscribe link / List-Unsubscribe header")
            if not (POSTAL_ADDRESS_RE.search(text) or has_repo_postal[root]):
                missing_parts.append("physical postal address footer")
            if missing_parts:
                line_no = text[: email_match.start()].count("\n") + 1
                findings.append(
                    Finding(
                        file=display_path,
                        line=line_no,
                        rule="MarketingEmailMissingCompliance",
                        severity="Blocking",
                        statute="CAN-SPAM (15 U.S.C. § 7704) / RFC 8058",
                        message=f"Marketing/waitlist email sender is missing: {', '.join(missing_parts)}.",
                        snippet=lines[line_no - 1].strip()[:160],
                    )
                )

        # 4. Subscription Checkout missing Renewal Disclosure / Consent / Self-Serve Cancel (CA ARL)
        sub_match = SUBSCRIPTION_RE.search(text)
        if sub_match:
            line_no = text[: sub_match.start()].count("\n") + 1
            if has_auth_or_pii[root] is None:
                has_auth_or_pii[root] = (fpath, line_no, lines[line_no - 1].strip()[:160])

            has_disclosure = bool(RENEWAL_DISCLOSURE_RE.search(text) or has_repo_renewal_disclosure[root])
            has_cancel = bool(CANCEL_PORTAL_RE.search(text) or has_repo_cancel_portal[root])
            missing_sub = []
            if not has_disclosure:
                missing_sub.append("adjacent renewal/consent disclosure")
            if not has_cancel:
                missing_sub.append("self-serve cancellation / billing portal")
            if missing_sub:
                findings.append(
                    Finding(
                        file=display_path,
                        line=line_no,
                        rule="SubscriptionCheckoutMissingDisclosure",
                        severity="Blocking",
                        statute="CA ARL (Bus. & Prof. Code § 17600–17606) / ROSCA",
                        message=f"Recurring subscription setup is missing: {', '.join(missing_sub)}.",
                        snippet=lines[line_no - 1].strip()[:160],
                    )
                )

        # 5. Track upload markers for repo-level DMCA check
        upload_match = UPLOAD_RE.search(text)
        if upload_match:
            line_no = text[: upload_match.start()].count("\n") + 1
            if root not in first_upload_hit:
                first_upload_hit[root] = (fpath, line_no, lines[line_no - 1].strip()[:160])
            if has_auth_or_pii[root] is None:
                has_auth_or_pii[root] = (fpath, line_no, lines[line_no - 1].strip()[:160])

        # 6. Public Signup missing Age Gate (COPPA / GDPR Art. 8)
        signup_match = SIGNUP_WORD_RE.search(text)
        form_match = FORM_MARKER_RE.search(text)
        cred_match = CREDENTIAL_FIELD_RE.search(text)
        if signup_match and form_match and cred_match:
            line_no = text[: form_match.start()].count("\n") + 1
            if has_auth_or_pii[root] is None:
                has_auth_or_pii[root] = (fpath, line_no, lines[line_no - 1].strip()[:160])
            if not AGE_GATE_RE.search(text):
                findings.append(
                    Finding(
                        file=display_path,
                        line=line_no,
                        rule="PublicSignupMissingAgeGate",
                        severity="Important",
                        statute="COPPA (16 CFR 312) / GDPR Art. 8",
                        message="Signup form collects credentials without an age gate or minimum-age check.",
                        snippet=lines[line_no - 1].strip()[:160],
                    )
                )

    # Repo-level Check 5: UploadsWithoutDmcaSafeHarbor
    for root, (fpath, line_no, snippet) in first_upload_hit.items():
        if not has_dmca.get(root, False):
            findings.append(
                Finding(
                    file=str(fpath),
                    line=line_no,
                    rule="UploadsWithoutDmcaSafeHarbor",
                    severity="Important",
                    statute="DMCA Safe Harbor (17 U.S.C. § 512(c))",
                    message="User file upload handler detected with no /dmca notice or DMCA takedown reference in the repository (also register Designated Agent at dmca.copyright.gov for $6).",
                    snippet=snippet,
                )
            )

    # Repo-level Check 7: AuthOrPiiWithoutLegalLinks
    for root, hit in has_auth_or_pii.items():
        if hit is None:
            continue
        fpath, line_no, snippet = hit
        missing_docs = []
        if not has_privacy.get(root, False):
            missing_docs.append("Privacy Policy")
        if not has_terms.get(root, False):
            missing_docs.append("Terms of Service")
        if missing_docs:
            findings.append(
                Finding(
                    file=str(fpath),
                    line=line_no,
                    rule="AuthOrPiiWithoutLegalLinks",
                    severity="Important",
                    statute="GDPR Art. 13 & 17 / CCPA-CPRA",
                    message=f"Auth, billing, email, or upload flow present without repo references to: {', '.join(missing_docs)}.",
                    snippet=snippet,
                )
            )

    # Repo-level Check 8: LicenseHygiene
    for root in manifest_roots:
        present_manifests = [root / name for name in sorted(MANIFEST_FILENAMES) if (root / name).is_file()]
        if not present_manifests:
            continue
        has_license_file = any((root / name).is_file() for name in LICENSE_FILENAMES)
        primary_manifest = present_manifests[0]
        if not has_license_file:
            findings.append(
                Finding(
                    file=str(primary_manifest),
                    line=1,
                    rule="LicenseHygiene",
                    severity="Important",
                    statute="OSS License & Attribution Hygiene",
                    message="Package manifest found at project root without a LICENSE or COPYING file.",
                    snippet=primary_manifest.name,
                )
            )

        root_license_str = ""
        pkg_json = root / "package.json"
        if pkg_json.is_file():
            try:
                pkg_data = json.loads(read_text_safe(pkg_json) or "{}")
                root_license_str = str(pkg_data.get("license", ""))
            except json.JSONDecodeError:
                root_license_str = ""
        elif (root / "Cargo.toml").is_file():
            cargo_txt = read_text_safe(root / "Cargo.toml") or ""
            m_lic = re.search(r'^license\s*=\s*"([^"]+)"', cargo_txt, re.MULTILINE)
            if m_lic:
                root_license_str = m_lic.group(1)

        if root_license_str and PERMISSIVE_OR_PROPRIETARY_RE.search(root_license_str):
            check_files = [m for m in present_manifests]
            if (root / "package-lock.json").is_file():
                check_files.append(root / "package-lock.json")
            for mf in check_files:
                mf_text = read_text_safe(mf) or ""
                for idx, line in enumerate(mf_text.splitlines(), start=1):
                    if '"license"' in line or "license" in line.lower() or "gpl" in line.lower():
                        # Avoid flagging the root license field itself
                        if idx <= 15 and mf in present_manifests and root_license_str in line:
                            continue
                        if GPL_RE.search(line):
                            findings.append(
                                Finding(
                                    file=str(mf),
                                    line=idx,
                                    rule="LicenseHygiene",
                                    severity="Important",
                                    statute="OSS Copyleft Compatibility",
                                    message=f"Strong-copyleft (GPL/AGPL) reference detected alongside permissive/proprietary license ({root_license_str}).",
                                    snippet=line.strip()[:160],
                                )
                            )
                            break

    blocking_count = sum(1 for f in findings if f.severity == "Blocking")
    important_count = sum(1 for f in findings if f.severity == "Important")

    manual_ops = []
    triggered_rules = {f.rule for f in findings}
    if "MarketingEmailMissingCompliance" in triggered_rules:
        manual_ops.append("CAN-SPAM: Verify a real street address, PO Box, or CMRA is set for marketing email footers.")
    if "UploadsWithoutDmcaSafeHarbor" in triggered_rules or first_upload_hit:
        manual_ops.append("DMCA: Register Designated Agent at dmca.copyright.gov ($6 fee, renew every 3 years) if accepting user uploads.")
    if "SubscriptionCheckoutMissingDisclosure" in triggered_rules:
        manual_ops.append("CA ARL / ROSCA: Have counsel verify trial/refund/renewal wording matches Stripe/billing flows.")
    if "AuthOrPiiWithoutLegalLinks" in triggered_rules or any(has_auth_or_pii.values()):
        manual_ops.append("Privacy & Terms: Verify Privacy Policy, Terms of Service, and subprocessor list are reviewed and current.")

    return {
        "files_scanned": len(repo_code_texts),
        "blocking": blocking_count,
        "important": important_count,
        "findings": [asdict(f) for f in findings],
        "manual_ops": manual_ops,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Scan a web/SaaS repository for common statutory and privacy compliance gaps."
    )
    parser.add_argument("paths", nargs="*", default=["."], help="Files or directories to scan (default: .)")
    parser.add_argument("--json", action="store_true", help="Print structured JSON output")
    parser.add_argument("--strict", action="store_true", help="Exit 1 on Important findings as well as Blocking")
    args = parser.parse_args(argv)

    try:
        report = scan_paths(args.paths)
    except FileNotFoundError as exc:
        print(f"Error: path not found: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for f in report["findings"]:
            print(
                f"[{f['severity']}] {f['file']}:{f['line']} ({f['rule']} — {f['statute']})\n"
                f"  {f['message']}\n"
                f"  Code: {f['snippet']}\n"
            )
        print(
            f"Summary: scanned {report['files_scanned']} code/template file(s) — "
            f"{report['blocking']} Blocking, {report['important']} Important finding(s)."
        )
        if report["manual_ops"]:
            print("\nManual / Ops checks:")
            for item in report["manual_ops"]:
                print(f"  - {item}")

    if report["blocking"] > 0:
        return 1
    if args.strict and report["important"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
