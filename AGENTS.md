# AGENTS.md (text-forge)

This repository is tooling: a MkDocs plugin + build scripts + a composite GitHub Action
for building “text projects” (Markdown chapters -> MkDocs site + EPUB).

The reference content repo is `whattodo` (github.com/bongiozzo/whattodo) — a separate repo,
used as a sibling peer directory for pipeline development, not a fixture inside this repo.

## Stack

- Language / runtime: Python >= 3.11 (`pyproject.toml`)
- Package manager: `uv` (see `uv.lock`); `pandoc` required for EPUB generation
- Run / check / lint: `make test` (full pytest suite), `make format` (ruff); pipeline preview lives in the content repo (`whattodo` is the reference): `make serve|epub|all`
- Owner: Shag; public repo of the shared-goals org
- Access limits: none beyond normal file ownership; no live service (static build tooling)
- Justified deviations: none — details for each Stack line live in the sections below (Key Paths, Tooling / Environment, Build commands)

## Key Paths

- `text_forge/plugin.py`: MkDocs plugin (theme overrides, editor integration, dev save endpoint)
- `text_forge/build.py`: Python build helpers wrapping the same scripts
- `text_forge/cli.py`: CLI entrypoint (`text-forge epub|build|info|obsidian install`; `combine` is TODO)
- `text_forge/obsidian/`: Obsidian plugin (`plugins/text-forge/`), Templater scripts (`scripts/`), templates (`templates/`), `hotkeys.json`, `templater.json`; installed into a vault via `text-forge obsidian install`
- `scripts/mkdocs-combine.py`: Stage 1 combiner (mkdocs.yml nav-driven)
- `scripts/pymdown-pandoc.lua`: Stage 2 Pandoc Lua filter (PyMdown blocks -> Pandoc-friendly)
- `scripts/process-epub-meta.py`: Metadata placeholder processor for `epub/book_meta.yml`
- `tests/`: pytest suite; fixtures in `tests/fixtures/` (`tests/test_i18n.py` pins the editor translations against `mkdocs/overrides/`)
- `mkdocs/overrides/`: Material theme overrides + editor UI
- `mkdocs/hooks/nobr_emoticons.py`: MkDocs hook wrapping ASCII emoticons in `md-nobr`
- `action.yml`: composite GitHub Action (runs pipeline inside GitHub Actions)

## Tooling / Environment

- Python: `>=3.11` (see `pyproject.toml`)
- Runner/package manager: `uv` (see `uv.lock`)
- Tests: `pytest` (dev dependency group)
- Formatting/lint: Makefile references `ruff` (ensure it exists in the uv env)
- External: `pandoc` is required for EPUB generation

Note: some environments don’t have `python` on PATH. Prefer `uv run python` / `uv run pytest`.

## Build / Lint / Test Commands

### Install

- `make install`
  - Runs `uv --project <repo> sync` for this repo.

### Format

- `make format`
  - Runs Ruff check --fix and Ruff format.

If `ruff` isn’t available, add it to the project dev deps and rerun `make install`.

### i18n consistency

- Part of the test suite, not a make target: `tests/test_i18n.py`
  - Validates `mkdocs/overrides/assets/js/translations.json` against HTML/JS usage
    (`data-i18n*` attributes and `t('key')` calls under `mkdocs/overrides/`).
  - Fails on a key the UI uses but the file lacks, and on a key nothing uses.

### Tests

- `make test`
  - Runs the full pytest suite (`uv run pytest`).

### Build Pipeline (as used by content repos)

Content repos use the text-forge CLI commands via their own Makefile
(not this repo's Makefile). `whattodo` is the reference content repo —
keep it as a sibling peer directory.

- Fast preview (no EPUB, no pandoc required):
  - `make serve` (in the content repo)

- Build EPUB only (requires `pandoc`):
  - `make epub`

- Full build (EPUB + site):
  - `make all`

- Clean outputs (build artifacts + livelib caches in whattodo):
  - `make clean`

## Tests (including single test)

The suite lives in `tests/` (~35 files). `tests/test_pipeline.py` validates the
build pipeline on self-contained fixtures in `tests/fixtures/`; the rest cover
the library modules, scripts and CLI wrappers the same way.

Recommended full run (from text-forge root):

- `make test`

Run a single test:

- `uv run pytest tests/test_pipeline.py -k test_combined_has_all_chapters -v`

Examples:

- `uv run pytest tests/test_pipeline.py -k combined -v`  # All combined tests
- `uv run pytest tests/test_pipeline.py -k pandoc -v`   # All pandoc tests

Notes:

- `tests/conftest.py` shortens pytest node IDs for cleaner output.
- Tests will skip if expected outputs/fixtures are missing.

## Code Style Guidelines

### Python

- Imports:
  - stdlib, then third-party, then local; keep imports at top unless there is a
    clear reason (plugin code sometimes lazy-imports).
- Formatting:
  - Prefer small helpers and clear intermediate variables over dense expressions.
  - Use f-strings; keep line lengths reasonable.
- Types:
  - Type public functions; keep `Optional[T]` vs `T | None` consistent within a file.
  - Use `pathlib.Path` for filesystem paths.
- Naming:
  - `snake_case` (functions/vars), `PascalCase` (classes), `UPPER_SNAKE_CASE` (constants),
    `_private` prefix for internal helpers.
- Error handling:
  - Prefer specific exceptions (`FileNotFoundError`, `subprocess.CalledProcessError`).
  - Use `subprocess.run(..., check=True)`; surface stderr on failure.
  - Avoid bare `except:`; catch narrowly and re-raise when appropriate.
- Logging/printing:
  - Scripts/CLI: `print()` / `click.echo()` is fine.
  - MkDocs plugin: use `logging.getLogger("mkdocs.plugins.text-forge")`.
- Safety:
  - Keep path-safety checks on the dev save endpoint (`/_text_forge/save`), ensuring
    writes stay within `docs_dir`.

### JavaScript (editor)

- Plain browser JS (no bundler). Current style is an IIFE with strict mode.
- Be defensive around DOM access and network calls.
- Avoid adding heavy dependencies; editor loads Pyodide dynamically.

### YAML

- mkdocs.yml may use custom tags like `!ENV`; loaders should ignore unknown tags rather
  than crash (see `scripts/mkdocs-combine.py`, `scripts/process-epub-meta.py`).
- Keep action/workflow versions pinned and inputs documented.

## Pipeline Stages

1) Combine chapters from `mkdocs.yml nav:` -> `build/text_combined.md` via `scripts/mkdocs-combine.py`
2) Normalize PyMdown `/// ... ///` blocks -> `build/pandoc.md` via `scripts/pymdown-pandoc.lua`
3) Process metadata placeholders from `epub/book_meta.yml` via `scripts/process-epub-meta.py`
4) Render EPUB via `pandoc` + `epub/epub.css` -> `build/text_book.epub`
5) Build MkDocs site into `site_dir`, then copy artifacts to `site_dir` root

Notes:

- `scripts/mkdocs-combine.py` is nav-driven and performs content transformations:
  adds a stable top anchor to each file's first H1 (derived from the file path),
  rewrites internal links to anchors, replaces inner content of `/// details ... ///`
  blocks with a source link, and appends chapter dates from frontmatter or Git history.
- If you change `scripts/mkdocs-combine.py` or `scripts/pymdown-pandoc.lua`:
  - update fixtures in `tests/fixtures/`
  - validate via `make test` (tests live in `tests/`)
- CI: the composite action in `action.yml` runs the same pipeline inside GitHub Actions
  (no `uv`) with pinned `mkdocs`/`mkdocs-material`/plugin versions; keep the pins in sync
  with `pyproject.toml` when bumping versions.

## Packaging Note

- `pyproject.toml` installs `mkdocs/overrides` + `mkdocs/hooks` into
  `sys.prefix/share/text-forge/...`
- `TextForgePlugin` looks there first and falls back to repo-relative paths for development
- Consequence: after editing anything under `scripts/`, `mkdocs/`, or `epub/`, the
  installed copy is stale and tests keep using the old file. Refresh it with
  `uv sync --offline --reinstall-package sg-text-forge` before running the pipeline
  tests — a silently unchanged lua filter looks exactly like a broken rule.
