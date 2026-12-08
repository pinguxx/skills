---
name: project-bootstrap-token-savings
description: Bootstrap new or existing repositories across any AI coding agent (Antigravity, Claude Code, Cursor, Codex, Gemini CLI, Windsurf, OpenCode, Cline) with universal token-saving ignore files (.aiignore, .antigravityignore, .cursorignore, .claudeignore), RTK (Rust Token Killer) detection/setup, Graphify AST graph indexing (graphifyy), and compact cross-agent rules (AGENTS.md + agent-specific rules). Use whenever starting a new project, initializing a repo, opening a cloud workspace without local tooling, or asking to set up token-saving guardrails, ignore files, RTK, or Graphify.
---

# Project Bootstrap Token Savings

Bootstrap any project workspace—local or cloud—with cross-agent token-saving guardrails, ignore files, terminal output compression (RTK), and AST structural mapping (Graphify) from the start.

## When to Use

- Starting a new project or initializing a repository
- Opening an ephemeral or cloud project workspace where local global tools (`rtk`, `graphify`) may not be pre-installed
- Setting up universal ignore files (`.aiignore`, `.antigravityignore`, `.cursorignore`, `.claudeignore`)
- Configuring `AGENTS.md` and agent-specific rules to enforce low-token workflows across every AI coding tool

## Steps

### 1. Inspect the Workspace Environment

Check the project root, active agent directories, and available CLI tools in a single shell command before modifying files:

```bash
ls -la && which rtk graphify uv pipx pip cargo brew npm python3 2>/dev/null || true
```

In Windows PowerShell, use:

```powershell
Get-ChildItem -Force
Get-Command rtk, graphify, uv, pipx, py, cargo, winget -ErrorAction SilentlyContinue
```

Identify:
- Project stack (Rust, Node/TypeScript, Python, Godot, or mixed)
- Existing ignore files or agent folders (`.antigravity/`, `.claude/`, `.cursor/`, `.codex/`, `.gemini/`)
- Whether `rtk` and `graphify` are already on `PATH`

Before installing global tools or modifying global agent configuration, explain the side effect and get the user's approval. Continue with project-local setup and fallback rules if they decline.

### 2. Create Universal Token-Saving Ignore Files

Create `.aiignore` in the project root (if missing) using `assets/ignore-template.txt`, tailored to the detected stack. Copy identical rules to `.antigravityignore`, `.cursorignore`, and `.claudeignore` so every coding agent respects the same context boundaries.

Always exclude:
- Dependency directories (`node_modules/`, `.venv/`, `venv/`, `vendor/`)
- Build artifacts and caches (`target/`, `dist/`, `build/`, `.next/`, `.nuxt/`, `.svelte-kit/`, `.cache/`, `__pycache__/`, `.godot/`)
- Lockfiles and minified bundles (`package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `bun.lockb`, `Cargo.lock`, `uv.lock`, `*.min.js`, `*.min.css`, `*.map`)
- Graph/index outputs and binary assets (`graphify-out/`, `.codegraph/`, `*.wasm`, `*.bin`, `*.sqlite`, `*.db`)

### 3. Detect or Bootstrap RTK (Rust Token Killer)

1. Check if `rtk` is already installed (`command -v rtk` on POSIX, `Get-Command rtk` in PowerShell). Run `rtk gain` to confirm it is Rust Token Killer; another unrelated Rust tool also uses the `rtk` name.
2. If missing, use an official installer for the platform:

```powershell
winget install --id rtk-ai.rtk --exact
```

   On macOS, prefer Homebrew:

```bash
brew install rtk
```

   On Linux, macOS, WSL, or Git Bash for Windows, use the official installer:

```bash
curl -fsSL https://raw.githubusercontent.com/rtk-ai/rtk/refs/heads/master/install.sh | sh
```

   Open a new terminal if needed so the updated `PATH` is loaded, then run `rtk gain` to verify it is Rust Token Killer. Do not use bare `cargo install rtk`; another unrelated project uses that crates.io package name. If the official installer is unavailable or blocked, skip installation and use the fallback rules in `AGENTS.md` (targeted `rg`, quiet flags, and `tail -n 60` on noisy builds). See the [official RTK installation guide](https://github.com/rtk-ai/rtk/blob/develop/INSTALL.md).
3. If the correct `rtk` is available, initialize hooks only for agents supported by the installed RTK version. Global initialization changes user-level agent configuration; explain the changes and get approval first.

```bash
# Run the matching agent hook(s) present in the workspace:
rtk init --agent antigravity   # if .antigravity/ or Antigravity is used
rtk init --agent claude        # if .claude/ or Claude Code is used
rtk init --agent cursor        # if .cursor/ or Cursor is used
rtk init --global --agent      # universal shell hook for Gemini CLI, Codex, Windsurf, Aider, OpenCode
```

### 4. Detect or Bootstrap Graphify (AST Code Map)

Note: The official PyPI package name is `graphifyy` (with two `y`s), which installs the `graphify` CLI.

1. Check if `graphify` is already installed (`command -v graphify`).
2. If missing and `uv`, `pipx`, or `pip` is available:
   - Install `graphifyy` (`uv tool install graphifyy`, `pipx install graphifyy`, or `pip install graphifyy`).
   - In Windows PowerShell, prefer `uv tool install graphifyy` or `pipx install graphifyy`; if using Python's pip, run `py -m pip install --user graphifyy`. Ensure the installed command directory is on `PATH`, open a new terminal if needed, and confirm `Get-Command graphify` succeeds before proceeding.
3. If `graphify` is available, build the local code-only AST map via CLI (never via LLM chat prompts, which wastes tokens) and register the agent integration and git hook:

```bash
graphify extract . --code-only
graphify install               # or platform-specific: graphify antigravity install / graphify cursor install / graphify install --platform codex
graphify hook install
```

4. Share the portable graph JSON while ignoring other generated output:
   - In `.gitignore`, ignore generated Graphify output but explicitly keep `graph.json` trackable. Replace a blanket `graphify-out/` rule (and any parent-directory ignore that prevents exceptions) with:

```gitignore
graphify-out/*
!graphify-out/graph.json
```

   - Add this line to `.gitattributes` so GitHub marks the shared graph as generated and omits its large JSON diff:

```gitattributes
graphify-out/graph.json linguist-generated=true -diff
```

   - Keep `graphify-out/` in `.aiignore`, `.antigravityignore`, `.cursorignore`, and `.claudeignore` to avoid loading generated data as raw context; agents can query it with Graphify instead.
   - Do not add `merge=graphify` unless a Graphify merge driver is installed and configured for everyone who needs to merge the file. The attribute alone does not provide a merge driver.

### 5. Write Cross-Agent Token Rules (`AGENTS.md` & Agent Rules)

Create or merge into `AGENTS.md` at the repository root using `assets/rules-template.md` (the cross-agent standard read by Codex, OpenCode, Cursor, Claude Code, Gemini CLI, and Antigravity). If `.antigravity/` exists, also copy or symlink the concise rules into `.antigravity/rules.md`. Keep total rules under 400 tokens so they do not inflate per-turn prompt overhead:

- Prefer `rtk` prefixed commands (`rtk git`, `rtk cargo`, `rtk npm`, `rtk pytest`) when `rtk` is installed.
- Query Graphify (`graphify-out/graph.json` or Graphify MCP) for symbol definitions and call graphs before reading full files.
- Never read lockfiles, `target/`, `node_modules/`, or build outputs directly.
- Scope file reads to targeted line ranges or symbol searches (`rg`) instead of dumping whole large files.

### 6. Verify Setup

Run a quick verification check and report a concise status summary:

```bash
ls -la .aiignore .antigravityignore .cursorignore .claudeignore AGENTS.md 2>/dev/null
command -v rtk && rtk --version || echo "rtk: not installed (fallback rules active)"
command -v graphify && ls -lh graphify-out/graph.json 2>/dev/null || echo "graphify: not installed (ripgrep rules active)"
```

In Windows PowerShell, verify with:

```powershell
Get-Item .aiignore, .antigravityignore, .cursorignore, .claudeignore, AGENTS.md -ErrorAction SilentlyContinue
if (Get-Command rtk -ErrorAction SilentlyContinue) { rtk gain } else { Write-Output "rtk: not installed (fallback rules active)" }
if (Get-Command graphify -ErrorAction SilentlyContinue) { Get-Item graphify-out/graph.json -ErrorAction SilentlyContinue } else { Write-Output "graphify: not installed (ripgrep rules active)" }
```

## Gotchas

- **PyPI package spelling:** Graphify is published on PyPI as `graphifyy` (two `y`s), though the CLI command itself is `graphify`.
- **Never run `/graphify` as an LLM prompt inside chat:** Always generate the graph locally with `graphify extract . --code-only` so zero AI tokens are spent indexing the repository.
- **Cloud sandbox constraints:** Cloud workspaces may lack Rust or Python toolchains or outbound package access. Always check `which` first, fall back gracefully if an install fails, and still generate the ignore files and `AGENTS.md` so token savings take effect immediately.
- **Keep rules short:** `AGENTS.md` is injected into context on every turn. Keep it under 400 tokens.
