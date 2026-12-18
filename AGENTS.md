# AGENTS.md

Guidance for agentic coding in this repo (`sanzhangshitou-skills`).

## What this repo is
- Skill collection/backup repo, not an app: no root build, lint, test, or CI config.
- Deliverables are `skills/<name>/` directories; each skill is loaded via `SKILL.md` (YAML frontmatter + instructions). Optional `references/`, `scripts/`, `assets/`, `templates/`, `agents/` are loaded on demand.
- Read `README.md` and `CLAUDE.md` first for inventory and repo-specific detail; treat them as the source for skill counts/layout.

## Commands (run from repo root)
- Install/sync to Claude (Windows): `robocopy ".\skills" "$env:USERPROFILE\.claude\skills" /E /NFL /NDL /NJH /NJN`
- Reverse sync local -> repo: `robocopy "$env:USERPROFILE\.claude\skills" ".\skills" /MIR /XJ /NFL /NDL /NJH /NJN` (`/XJ` skips junctions; do not mass-delete unrelated local-only dirs without checking).
- Validate one skill: `python -X utf8 skills\skill-creator\scripts\quick_validate.py skills\<name>` (needs `pyyaml`).
- Line-ending audit: `git ls-files --eol`
- No repo-wide test suite. Only some upstream skills have their own tests (e.g. `skills/sculta`: `npm test`, `npm run test:tear`, `cargo test`); run them only when working inside that skill.

## Editing rules / gotchas
- Keep changes minimal and skill-scoped; do not reformat unrelated files.
- `SKILL.md` frontmatter: keep the skill's existing format. New skills: minimal `name` + `description`. `description` controls triggering—make it concrete.
- `quick_validate.py` requires LF frontmatter (`^---\n...`), only allows keys `name, description, license, allowed-tools, metadata, compatibility`, and checks kebab-case `name` (<=64) and description (<=1024). It does NOT check dir name == frontmatter `name`; do not rename based on assumption.
- On Windows, run validator with `python -X utf8 ...`; without it, non-ASCII `SKILL.md` can fail with `UnicodeDecodeError` before validation.
- Text is UTF-8 no BOM. `.gitattributes` enforces LF for text/`.sh`/`.py` and CRLF for `.bat/.cmd/.ps1`; it does not rewrite existing working-tree files. Do not commit mass CRLF->LF churn. If you touch a CRLF `.sh`, convert it to LF.
- `.gitignore` intentionally keeps `*.class` (`java-heap-analysis` fixture) and `memory.md`; do not ignore them.
- Preserve third-party licenses/metadata in skill dirs (`LICENSE*`, notices, `_skillhub_meta.json`, icons). Repo is MIT; `docx/pdf/pptx/xlsx/frontend-design/mcp-builder/skill-creator` are Apache-2.0, `sculta` is GPL-3.0, `game-development-pro` is MIT.

## When adding/removing/renaming a skill
- Update `README.md` skill tables/category, total skill/file/size counts, large-skill notes, and license table.
- Keep `CLAUDE.md` consistent when repo conventions/commands change.
- Do not create junk (`node_modules`, `__pycache__`, `.venv`, secrets, cookies, tokens, `.env`).
