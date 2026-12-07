# Workspace Token & Tooling Rules

## Context Hygiene
- Never read lockfiles, `target/`, `node_modules/`, `dist/`, or `graphify-out/` directly.
- Use `rg` (ripgrep) or targeted line ranges instead of reading entire files over 300 lines.

## CLI Compression (RTK)
- If `rtk` is installed on `PATH`, prefix noisy commands with `rtk` (`rtk git`, `rtk cargo`, `rtk npm`, `rtk pytest`, `rtk ls`).
- If `rtk` is unavailable in this environment, pass quiet flags (`--quiet`, `-q`) and pipe verbose test/build logs through `tail -n 60`.

## Structural Navigation (Graphify)
- If `graphify` / Graphify MCP is available, query `graphify-out/graph.json` (or `graphify query`) for function definitions, imports, and callers before opening multiple source files.
- Keep the graph updated via `graphify extract . --code-only` (never via LLM chat prompts).
