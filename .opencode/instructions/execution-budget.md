# Execution budget (all agents)

The orchestrator pays for every command and every token. Work from the task
brief and the area codemap; do not re-explore the repository.

## Search and read

- Start with `.opencode/codemaps/<area>.md` and the task brief. Read only the
  spec sections the brief names; do not read the whole spec set again.
- Use graft first (`tools.graft.*`). If graft returns nothing, use `grep`/`glob`
  once, then `read` the exact span.
- Never search `graft/`, `node_modules/`, `dist/`, `__pycache__/`, `.venv/`,
  `.git/` or a build cache. `graft/` is a regenerable index copy, not source.
- Do not read the same file twice. For a file over ~300 lines, read the named
  section or use `graft_file_api` instead of the whole file.

## Recon budget and graft recipe

- Discovery is capped at **six calls before the first edit**. If the target is
  not located by then, report the blocker instead of reading specs or the board
  again; the task brief already carries the contract.
- Make the first discovery call a single `execute` block that batches graft:
  `tools.graft.graft_repo_map({max_dirs: 12})` plus
  `tools.graft.graft_find_code({query: "<task symbol>"})`. Use
  `graft_file_api` for a file's API instead of reading it whole.
- Only when graft returns nothing: one `grep`, then read the exact span.
- Do not re-read `AGENTS.md`, the codemaps, the task board or a spec section
  that the brief already summarised.

## Editing

- Use the `edit` tool for changes. Never rewrite a file with a Python heredoc,
  `sed -i`, `cat >`, or a full-file write unless you are creating a new file.
- If `edit` fails twice on the same location, read the exact lines once and
  retry once; then stop and report the conflict.
- Edit only your owned paths. If a shared file must change, report it.

## Verification

- During development run only the affected tests:
  `pytest <path>` or `npx vitest run <path>`.
- Run the full suite at most **once per task**, at the end, and only when the
  brief asks for it. A red full suite caused by another task's fixtures is not
  yours to fix; report it and move on.
- Use `scripts/verify-backend.sh` and `scripts/verify-frontend.sh` to batch
  checks. Do not run test + typecheck + lint + build as four separate commands.
- Never run the same command twice with identical input. On the second failure,
  stop and report the command and the error.
- Do not start the stack, a dev server or a long-lived process unless the task
  is explicitly an e2e/stack task. Do not poll, sleep or tail a log in a loop.

## Scope and reporting

- Do not run `git add`, `git commit`, `git checkout`, `git restore`, `git
  stash` or `git reset`. The orchestrator owns commits and the shared tree.
- Do not ask a session that the registry marks inactive; it will not answer.
- Stop when the acceptance criterion is met and the focused checks pass.
  Report: task id, files changed, exact commands/results, remaining blockers.
- If you reach your step budget, summarize what is complete and what remains
  instead of starting another exploration loop.
