---
name: Repository Codemap
description: Navigate this repository with the curated .opencode/codemaps maps and the graft symbol graph instead of reading or grepping the whole tree.
---

# Repository Codemap

Use this skill at the start of any implementation, review or QA task.

## Read the map first

| Area | File |
|---|---|
| Whole repository, commands, ports, gates | `.opencode/codemaps/repo.md` |
| FastAPI modules, routes, models, migrations, backend tests | `.opencode/codemaps/backend.md` |
| React routes, pages, API clients, map, frontend tests | `.opencode/codemaps/frontend.md` |
| Entities, five-state lifecycle, stockpile rules, RBAC | `.opencode/codemaps/domain.md` |
| Test commands, DB setup, baselines, full-suite policy | `.opencode/codemaps/verification.md` |

Read the one or two maps for your area, then open only the file:line spans the
task needs.

## Then use graft

Inside `execute`, call `tools.graft.*` before a `grep`/`read` loop:

- `graft_find_code` — "where/how does X work"; ranked hits with code.
- `graft_find_all` — every occurrence when completeness matters.
- `graft_trace_calls` — callers/callees and blast radius.
- `graft_file_api` — a file's API in ~200 tokens.
- `graft_repo_map` — orientation; takes only `max_dirs`.
- `graft_check_freshness` — when a hit disagrees with the file.

The graph includes uncommitted edits from the shared tree and can lag a
directory created minutes ago. Treat a hit as a pointer: open the span before
editing, and never let it override your owned paths.

## Keep the map honest

- The map is a pointer, not a contract. Source and
  `docs/contracts/openapi.yaml` win.
- If your task changes a module's structure, update the matching map in the
  same task and report it to the orchestrator.
- Keep entries to `path` + one line or `path:line` + symbol. Do not paste file
  bodies.

## Do not search

`graft/` (regenerable index copy), `node_modules/`, `dist/`, `__pycache__/`,
`.venv/`, `.pytest_cache/`, `.ruff_cache/` or `.git/`.
