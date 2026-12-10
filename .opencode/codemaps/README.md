# Code maps

Compact orientation for subagents. Read the map for your area before searching.

| File | Use |
|---|---|
| `repo.md` | Top-level layout, entry points, runtime, test DB, gates, commits |
| `backend.md` | FastAPI modules, routes, models, migrations, backend tests |
| `frontend.md` | React routes, pages, API clients, map, frontend tests |
| `domain.md` | Entities, five-state lifecycle, stockpile rules, RBAC |
| `verification.md` | Exact commands, DB setup, suite baselines, targeted-first policy |

Rules:

- These maps are pointers, not contracts. Source code and
  `docs/contracts/openapi.yaml` win when they disagree.
- Keep entries to `path` + one line or `path:line` + symbol. Do not paste file
  bodies; link the span instead.
- Update the map when a task changes that area's structure. The orchestrator
  commits it with the task.
- Never search `graft/`, `node_modules/`, `dist/`, `__pycache__/`, `.venv/` or
  `.git/`. `graft/` is a regenerable index copy, not source.
