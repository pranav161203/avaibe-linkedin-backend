# CLAUDE.md

All rules and the full folder map live in AGENTS.md, which is imported below. Edit rules there, not here.

@AGENTS.md

## Claude Code specifics

- Before starting a phase of the plan, read [docs/MILESTONES.md](docs/MILESTONES.md) and the matching file in
  [docs/design/](docs/design/).
- The project runs on Windows. Use the shell syntax of the tool you call (PowerShell or Bash); the virtualenv is
  `.venv\Scripts\`.
- Never print or paste secrets from `.env` or Render, and never point a command at the live Neon database unless the
  person asks for exactly that.
