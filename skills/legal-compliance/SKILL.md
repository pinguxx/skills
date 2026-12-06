---
name: legal-compliance
description: "Audit web apps, SaaS products, and public launches for common statutory and privacy compliance risks covering COPPA/GDPR age gating, self-hosted fonts vs. third-party IP leaks, CIPA session replay and tracker consent, CAN-SPAM email headers and footers, California ARL subscription renewal disclosures, DMCA safe harbor for user uploads, Privacy/Terms/account deletion, and OSS license hygiene."
---

# Legal & Launch Compliance Hygiene

Technical engineering audit for common statutory liability traps in public web apps and SaaS launches. This is an engineering hygiene check, not legal advice; legal copy, filings, and jurisdiction-specific counsel reviews must be handed off as manual tasks.

Categorize every finding as **Blocking** (active statutory-exposure code pattern such as unconsented third-party requests, active session replay without consent, missing marketing unsubscribe, or hidden auto-renewal terms), **Important** (missing policy/deletion/DMCA/age-gate/license plumbing), or **Manual / Ops** (real-world registrations, addresses, or legal review) with exact `file:line` references and concrete code fixes.

## 1. Applicability Scoping

Before auditing, determine which surfaces exist in the repository and skip rules that do not apply:
- **Marketing / waitlist emails:** Skip CAN-SPAM rules if the repo sends no non-transactional or broadcast email.
- **Recurring payments:** Skip CA ARL / ROSCA rules if there are no subscriptions or auto-renewing plans.
- **User uploads / public UGC:** Skip DMCA safe harbor rules if users cannot upload files, avatars, media, or public posts.
- **Public consumer vs. B2B / internal tool:** Apply COPPA age gating strictly on public consumer or mixed-audience signups. For B2B or internal apps, avoid unnecessary full date-of-birth collection (GDPR Art. 5 data minimization) and use minimum-age attestation in Terms acceptance instead.

## 2. Signup, Age Gating & Minors (`COPPA` 16 CFR 312 / `GDPR` Art. 8)

- **Neutral Age Screen:** On public consumer signups, ask for birth year/DOB (neutral prompt without coaching users to enter an adult age) or enforce regional minimum-age checks (`13` in US/COPPA, `13–16` across EU/GDPR states).
- **Block Under-Age Signups Before Tracking:** Reject accounts below the statutory threshold unless verified parental consent is implemented, and do not load analytics cookies or marketing pixels before the age check passes.
- **Data Minimization:** Store minimum-age eligibility or verified-adult flags rather than retaining raw birthdates when DOB is not needed for the product.

## 3. Third-Party Fonts & Asset CDNs (`GDPR` Art. 6 & 82, `LG München I` 3 O 17493/20)

- **No Remote Font Requests:** Never fetch fonts from `fonts.googleapis.com` or `fonts.gstatic.com` in HTML `<link>`, CSS `@import`, or JS loaders without prior consent. Each page load leaks visitor IP addresses to third-party servers.
- **Self-Host Fonts or Use System Stacks:** Serve local `.woff2` assets from the app origin via `@fontsource/*` or local `@font-face` rules, or rely on system font stacks.
- **Audit First-Paint Third-Party Requests:** Check `<head>` stylesheets, icon CDNs, and analytics embeds to confirm no third-party tracker or remote font fires before consent.

## 4. Session Replay, Analytics & Tracking Pixels (`CIPA` Cal. Penal Code § 631 to 632 / `ePrivacy`)

- **Default Replay Off:** Session recording captures clicks, scrolls, and keystrokes. Keep session replay off by default (`disable_session_recording: true` in PostHog; omit or gate `Sentry.replayIntegration`, LogRocket, FullStory, Hotjar, Microsoft Clarity).
- **Consent-Gate Trackers & Pixels:** Load session replay, ad pixels (`fbq`, `ttq`), and third-party support widgets only after explicit opt-in consent, and honor `navigator.globalPrivacyControl`.
- **Mask Inputs & Sensitive Routes:** Masking (`maskAllInputs: true`, `ph-no-capture`, `rr-block`) does not replace prior consent. Even post-consent, enable strict input masking and exclude auth, password, token, and payment routes from recording.

## 5. Waitlist, Launch & Marketing Emails (`CAN-SPAM` 15 U.S.C. § 7704 / RFC 8058)

- **Separate Transactional vs. Marketing:** Password resets and receipts may omit unsubscribe links; waitlist launches, newsletters, lifecycle drips, and promotional broadcasts must include full marketing compliance headers and footers.
- **One-Click Unsubscribe & Link:** Include a visible working unsubscribe link in the email footer plus `List-Unsubscribe` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click` headers on marketing sends.
- **Physical Postal Address:** Render a valid physical street address, registered PO Box, or CMRA address in every marketing email footer (`Manual / Ops` to verify a real address is configured in env/config).
- **Truthful Headers & Opt-Out Sync:** Use accurate `From` / `Reply-To` metadata and non-deceptive subjects; store `unsubscribed_at` / `marketing_opt_in` in the database and enforce suppression before every send (honor opt-outs promptly, well inside the 10-business-day statutory limit).

## 6. Subscriptions & Auto-Renewal Checkout (`CA ARL` Cal. Bus. & Prof. Code § 17600 to 17606 / `ROSCA`)

- **Clear Renewal Terms Next to Checkout CTA:** Display price, billing frequency, automatic renewal notice, trial-to-paid conversion pricing/date, and cancellation instructions directly adjacent to the subscribe button instead of burying them in a modal or Terms link.
- **Affirmative Consent:** Capture explicit agreement to recurring billing before charging (for example `consent_collection: { terms_of_service: 'required' }` in Stripe Checkout or an unchecked consent checkbox).
- **Post-Purchase Acknowledgment:** Email a confirmation receipt stating the recurring terms, renewal schedule, and cancellation link.
- **Self-Serve Online Cancellation:** Provide a direct, online cancellation path (such as Stripe Billing Portal / in-app Cancel button) at least as easy as signup; never require phone calls or support tickets for online signups.

## 7. User Uploads & UGC Safe Harbor (`DMCA` 17 U.S.C. § 512(c))

- **Takedown Policy Page:** Any app accepting user-uploaded avatars, files, attachments, or public UGC needs a `/dmca` (or Legal section) page specifying how copyright owners submit takedown notices and counter-notices.
- **Takedown & Repeat-Infringer Workflow:** Provide an admin/moderator path to disable flagged assets promptly and track repeat-infringer strikes (`dmca_strikes` or account suspension) so Section 512 safe harbor conditions hold.
- **Designated Agent Filing (`Manual / Ops`):** Flag registering a DMCA Designated Agent at `dmca.copyright.gov` ($6 filing fee, renewed every 3 years) with contact info matching the published `/dmca` page.

## 8. Privacy Policy, Terms, Consent & Data Deletion (`GDPR` Art. 13 & 17 / `CCPA-CPRA`)

- **Accessible Legal Links:** Link Privacy Policy and Terms of Service on signup forms, checkout screens, and app footers.
- **No Pre-Checked Consent Boxes:** Marketing opt-ins, cookie toggles, and legal acknowledgments must start unchecked.
- **Account Deletion & Export:** Apps storing user accounts or PII must expose working account/data deletion (cascading user records, uploads, and active tokens) rather than silent soft-deletes that retain unpurged PII.

## 9. Open-Source License & Attribution Hygiene

- **Explicit Repository License:** Include a `LICENSE` file in public repositories (`package.json`, `Cargo.toml`, `pyproject.toml`).
- **Copyleft Dependency Check:** Flag strong-copyleft (`GPL`, `AGPL`) dependencies inside permissive (`MIT`, `Apache-2.0`, `BSD`) or proprietary applications for removal or legal review before distribution.

## 10. Automated & Manual Verification

Run the bundled scanner across the target repository from its checkout or installed skill folder:

```bash
python3 scripts/scan_legal_hygiene.py <path>
# Or from an installed global skill:
python3 ~/.agents/skills/legal-compliance/scripts/scan_legal_hygiene.py <path>
# Strict mode (fails on Important as well as Blocking) or JSON output:
python3 scripts/scan_legal_hygiene.py <path> --strict --json
```

Verification requirements before closing an audit:
1. Confirm the scanner exited validly (`0` for clean, `1` for findings) and inspect every reported `file:line`; do not treat a crashed run (`2`) as zero findings.
2. Re-check consent gating and database suppression logic manually where third-party SDK wrappers hide init options.
3. Explicitly list every triggered **Manual / Ops** requirement for the founder or legal counsel:
   - Physical postal mailing address for marketing email footers.
   - `dmca.copyright.gov` Designated Agent registration ($6 fee, 3-year renewal) if user uploads/UGC exist.
   - Counsel review of Privacy Policy, Terms of Service, refund/trial wording, and vendor DPAs / subprocessor disclosures.
