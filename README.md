# text-forge

Text Forge is a toolkit for working with long-form Markdown as a living text: a website, a book, an editable workspace, an AI-readable corpus, and a source model for agent memory and future meaning graphs.

It grew out of the `whattodo` / WTD approach — **Жизнь как Текст** (“Life as Text”): important thinking should remain plain, readable, public, versioned, and useful to both humans and agents. Markdown stays the roots. Everything else is a projection.

## Shared Goals Repository Map

> [!NOTE]
> Read the repositories in this order when you need the whole system context:
>
> 1. [shared-goals/prd](https://github.com/shared-goals/prd) — product decisions, acceptance criteria, implementation contract, history, and research.
> 2. [shared-goals/instance](https://github.com/shared-goals/instance) — platform API, persistence, authentication, and backend tests.
> 3. [shared-goals/skill](https://github.com/shared-goals/skill) — Hermes skill set and local client connector for agents.
> 4. [shared-goals/text-forge](https://github.com/shared-goals/text-forge) — Markdown tooling, Obsidian helpers, publishing, inventory, and Hindsight projection.
> 5. [bongiozzo/whattodo](https://github.com/bongiozzo/whattodo) — the reference public WTD Markdown text and laptop operator workflow; a fork publishes its own site and the flow stays the same.
>
> The canonical component map lives in `shared-goals/prd`.

This repository owns the text tooling and projection layer. It does not own platform goals, contracts, commits, or private `Compass.md` updates.

[![PyPI](https://img.shields.io/pypi/v/sg-text-forge)](https://pypi.org/project/sg-text-forge/)
[![Python](https://img.shields.io/pypi/pyversions/sg-text-forge)](https://pypi.org/project/sg-text-forge/)
[![License](https://img.shields.io/github/license/shared-goals/text-forge)](LICENSE)

## The idea

A meaningful text is not only a page to publish. It is also:

- a book to read offline;
- a website with stable public addresses;
- an Obsidian workspace for continuous work;
- a corpus for search, review, and AI feedback;
- a memory substrate for agents;
- a future graph of sections, concepts, references, aliases, and changes.

Text Forge keeps these roles connected through one source of truth:

```text
plain Markdown + MkDocs navigation + Git history
        ↓
Text Forge source model
        ↓
website / EPUB / Obsidian helpers / AI-readable export
        ↓
inventory → memory projections → meaning graph projections
```

The key principle is: **do not pollute the source text with infrastructure concerns**. Keep Markdown readable. Put publication, memory, graph, and agent mechanics into generated layers.

## Life as Text

The WTD approach treats life, work, product thinking, references, doubts, and decisions as a text that can be revised, linked, published, questioned, and remembered.

That creates a different kind of tooling requirement:

- chapters can be published or still in draft, but both may be useful for feedback;
- explicit anchors are public addresses for ideas, not just HTML implementation details;
- source history matters because meanings evolve;
- agents should cite sections, not vaguely “remember something”; 
- future tools should map meanings without forcing technical IDs into the Markdown.

Text Forge is the infrastructure layer for that workflow.

## What Text Forge does today

### Publish a MkDocs text as a website

Text Forge extends MkDocs Material with:

- theme overrides;
- custom partials and assets;
- source links;
- download/header integrations;
- experimental browser editor integration;
- custom content blocks used by long-form text projects.

### Build an EPUB

The same source can become an EPUB:

- chapters are combined from `mkdocs.yml` navigation;
- PyMdown syntax is normalized for Pandoc;
- assets are bundled;
- metadata can include Git-derived dates/versioning;
- output is compatible with normal e-readers;
- every generated XHTML document is validated: a chapter that cannot be parsed
  fails the build instead of shipping a book whose pages silently disappear.

### Embed a video

A video lives in the text as a marker, not as raw HTML:

```markdown
![type:video](https://www.youtube.com/embed/LN6jA_brXXs "Webzavod 1997")
```

On the site the marker becomes a responsive player (16:9, `loading="lazy"`, a proper
referrer policy). In the EPUB it becomes a plain link — "▶ Webzavod 1997" — because
e-readers ignore iframes and Pandoc would otherwise pull the page behind the URL
into the book as a media file. The syntax is the one the `mkdocs-video` plugin uses,
so the source stays portable. Switch it off with `video_embeds: false`.

### Edit text in Obsidian

The primary editing workflow is local Markdown editing in Obsidian. Text Forge
ships Obsidian helpers for block insertion, internal links, image insertion,
and repeatable vault setup through content-repo Makefile targets such as
`make obsidian`.

### Browser editor experiment

The browser-based live editor is experimental and currently parked. It remains
available as a code path for experiments, but it is not the main writing
workflow. Prefer Obsidian for real text editing, then use Text Forge to publish,
export, inventory, and project the text into agent memory.

### Export for AI and agents

Text Forge can generate AI-readable material:

- combined Markdown export;
- normalized anchors and links;
- privacy-first behavior: AI-readable export is opt-in.

### Generate a source inventory

The next layer is a deterministic inventory of the text:

```text
Markdown files + mkdocs.yml + Git metadata
        ↓
chapters, sections, anchors, line ranges, URLs, draft/published status
```

This inventory is the common input for downstream tools. They should not reimplement MkDocs parsing.

Current building block:

```text
scripts/wtd-inventory.py
```

Despite the name, it is the first implementation of a broader pattern: derive a stable source model from a MkDocs text project.

### Project text into agent memory

Text Forge also includes a public Hindsight adapter:

```text
scripts/hindsight-ingest.py
```

It consumes inventory JSON and writes citable documents into Hindsight. This makes a text available to agents as structured memory while preserving public URLs, GitHub source links, chapter/section identity, and tags.

Recommended ownership framing for retain quality and attribution stability:

- context should explicitly state ownership, for example: `WTD roots corpus authored by User; Assistant is reader.`
- metadata should keep machine-readable provenance fields: `text_author=User`, `reader=Assistant`.

The public adapter is intentionally infrastructure-neutral. Private paths, hostnames, bank names, backups, and operational rituals belong in local Hermes skills or wrappers.

See:

- [`docs/hindsight-memory.md`](docs/hindsight-memory.md) — reference for the Hindsight projection shape;
- [`docs/hindsight-memory/SKILL.md`](docs/hindsight-memory/SKILL.md) — example Hermes skill workflow using Text Forge scripts.

## The architecture

Text Forge is not meant to become a monolith. It should be the reusable source-model layer.

```text
                  ┌────────────────────┐
                  │ plain Markdown text │
                  └─────────┬──────────┘
                            │
                  ┌─────────▼──────────┐
                  │ MkDocs + Git roots │
                  └─────────┬──────────┘
                            │
                  ┌─────────▼──────────┐
                  │ Text Forge model   │
                  └─────────┬──────────┘
                            │
        ┌───────────────────┼────────────────────┐
        │                   │                    │
┌───────▼────────┐  ┌───────▼────────┐  ┌────────▼─────────┐
│ Website / EPUB │  │ Agent memory   │  │ Meaning graph    │
│ EPUB / AI md   │  │ Hindsight etc. │  │ future layer     │
└────────────────┘  └────────────────┘  └──────────────────┘
```

For WTD specifically:

```text
WTD roots
  = source Markdown, anchors, references, Git history

WTD Hindsight corpus
  = agent-memory projection of those roots

WTD graph
  = future meaning representation: concepts, mappings, aliases, splits, merges, evolution
```

The graph can eventually preserve anchor renames and section mappings without adding hidden metadata comments to the Markdown.

## Drafts and public addresses

Text Forge distinguishes:

- **published chapters** — included in `mkdocs.yml` navigation and released in the table of contents;
- **draft chapters** — Markdown files under `docs_dir` but not in navigation yet.

Draft does not mean useless or private. A draft page may still have a stable preview/public URL and can be used for feedback, review, and memory. It is simply not part of the released table of contents.

Explicit heading anchors are treated as public addresses for ideas:

```markdown
## Form of the Book {#book_form}
```

A chapter with no anchored headings still has a chapter-level address:

```text
https://example.org/chapter-slug/
```

This is enough for the source. More complex identity mapping belongs in a generated graph layer, not in the Markdown.

## Installation

### Python package

```bash
pip install sg-text-forge
```

### GitHub Action

```yaml
# .github/workflows/publish.yml
- uses: shared-goals/text-forge@main
  with:
    mkdocs_config: mkdocs.yml
    docs_dir: text/ru
    site_dir: public/ru
```

## Quick start

### Peer layout for local content repos

When using a local content repo such as `whattodo`, the default convention is to keep it as a peer directory:

```text
work/
  text-forge/
  whattodo/
```

`whattodo/Makefile` uses:

```makefile
TEXT_FORGE_DIR ?= ../text-forge
```

So local script routes resolve from the content repo to this toolkit repo without hardcoded machine-specific paths.

Add the plugin to `mkdocs.yml`:

```yaml
plugins:
  - text-forge:
      editor_enabled: false
      nobr_emoticons_enabled: true
      downloads_enabled: false
      ai_readable_enabled: false
      epub_title: "My Book"
      epub_author: "Author Name"
```

Keep `editor_enabled` off unless you are explicitly testing the parked browser
editor. For day-to-day writing, use the Obsidian helper workflow from the
content repository.

Build EPUB:

```bash
text-forge epub --config=mkdocs.yml --build-dir=build
```

Build complete site:

```bash
text-forge build --config=mkdocs.yml --build-dir=build
```

Generate inventory:

```bash
python scripts/wtd-inventory.py --config mkdocs.yml --include-drafts --format json
```

Dry-run a Hindsight memory projection:

```bash
python scripts/wtd-inventory.py --config mkdocs.yml --include-drafts --format json \
  | python scripts/hindsight-ingest.py \
      --api-url http://localhost:8889 \
      --bank hermes \
      --strategy wtd-primary \
      --dry-run
```

## CLI commands

### `text-forge epub`

Build EPUB from a MkDocs project.

```bash
text-forge epub [OPTIONS]

Options:
  --config PATH      Path to mkdocs.yml (default: mkdocs.yml)
  --build-dir PATH   Build output directory (default: build)
```

### `text-forge build`

Build complete site: EPUB + MkDocs site.

```bash
text-forge build [OPTIONS]

Options:
  --config PATH              Path to mkdocs.yml (default: mkdocs.yml)
  --build-dir PATH           Build directory (default: build)
  --site-dir PATH            MkDocs output (default: from mkdocs.yml)
  --strict/--no-strict       Fail on warnings (default: true)
  --copy-artifacts/--no-copy-artifacts
                             Copy EPUB to site root (default: true)
  --create-404-redirect/--no-create-404-redirect
                             Create 404.html for /ru/* redirects (default: true)
```

## Bootstrap a content repo: `text-forge install`

### The HTTPS door (existing repos)

Read the script first, then run it in your text repo: it installs uv
(user-level, no sudo) and the `sg-text-forge` CLI, checks pandoc (EPUB only),
then previews what `text-forge install` would do. Nothing is written until
`--apply`:

```bash
curl -fsSL https://raw.githubusercontent.com/shared-goals/text-forge/main/scripts/install.sh | less  # read it
curl -fsSL https://raw.githubusercontent.com/shared-goals/text-forge/main/scripts/install.sh | sh      # dry run
curl -fsSL https://raw.githubusercontent.com/shared-goals/text-forge/main/scripts/install.sh | sh -s -- --apply
```

Requires `sg-text-forge` ≥ 0.9 (the `install` command); the script installs
the latest PyPI release. New repos can instead start from the text-template
repository once it exists.

`text-forge install` writes the publishing plumbing into a content repo so a push
publishes a site, without hand-copying workflow YAML. It is **dry-run by default**:
nothing is written until you pass `--apply`.

```bash
text-forge install                      # dry run: print what would happen
text-forge install --apply            # write it
text-forge install --dir ../my-text-repo --docs-dir text --apply
text-forge install --config mkdocs.yml --apply   # non-standard config file name

Options:
  --dir PATH        Target repo root (default: current directory)
  --apply/--dry-run Write the files (default: --dry-run)
  --docs-dir NAME   MkDocs docs_dir of the target repo (default: text)
  --config NAME     mkdocs config file name (default: mkdocs.yml)
```

### File classes

Every path install can see falls into exactly one class, and the class decides
what a re-run does:

| Class       | Files                                          | Re-run behaviour                                     |
| ----------- | ---------------------------------------------- | ---------------------------------------------------- |
| `generated` | `.github/workflows/publish.yml`, the Makefile block between the markers | overwritten on every `--apply` |
| `seed`      | `mkdocs.yml`, `epub/book_meta.yml`, `.gitignore` lines | created only when missing; afterwards the repo owns the file |
| `never`     | everything under `--docs-dir`, plus any author-written Makefile target | never written, only reported |

The report prints one line per offered file with the action taken
(`created` / `updated` / `identical` / `skipped`), collapses protected text into a
`never N file(s) under <docs_dir>/` count, and ends with next steps. A dry run
spells offered files as `planned`. `InstallReport` (in `text_forge/install.py`)
carries the same data for tooling.

The one exception to “seed files are never rewritten”: on an existing
`mkdocs.yml`, install upserts a `- text-forge:` entry into `plugins:` and nothing
else. `nav:` — and every other key — is preserved byte-for-byte.

### Makefile marker protocol

The generated Makefile targets live between two marker lines:

```make
# >>> text-forge (generated)
# Generated by `text-forge install --apply`; edit outside the markers.
# Deps come from PyPI via uv, so this works without a local checkout.
.PHONY: build epub serve clean
build: ## build via text-forge
	uv run --with sg-text-forge text-forge build
epub: ## epub via text-forge
	uv run --with sg-text-forge text-forge epub
serve: ## serve via text-forge
	uv run --with sg-text-forge mkdocs serve
clean: ## clean via text-forge
	rm -rf build/ public/
# <<< text-forge (generated)
```

- Everything outside the markers belongs to the author and is preserved verbatim.
- A re-run replaces only the block between the markers, in place-order, and never
  duplicates it. Stale content inside the block is dropped.
- **Conflict rule:** if a target name (`build` / `epub` / `serve` / `clean`)
  already exists *outside* the markers, that target is skipped — the author's
  version wins — and the skip is reported as `conflict: <target>`. The remaining
  targets are still written.
- If a repo has no `--docs-dir`, the pipeline targets (`build`, `epub`, `serve`)
  are skipped as well, because `mkdocs.yml` cannot be seeded without markdown;
  `clean` is still emitted.

### The generated Pages facade

`.github/workflows/publish.yml` in the content repo is a thin facade — it owns no
build logic and contains no branch gate:

```yaml
# Generated by `text-forge install --apply`. Edits will be overwritten.
# The @v2 ref is the text-forge support contract: refresh it by re-running
# `text-forge install --apply` after the toolkit publishes a new major.
name: publish
'on':
  push: {}
  workflow_dispatch: {}
permissions:
  contents: read
  pages: write
  id-token: write
concurrency:
  group: pages
  cancel-in-progress: true
jobs:
  publish:
    uses: shared-goals/text-forge/.github/workflows/publish.yml@v2
    with:
      mkdocs_config: mkdocs.yml
      docs_dir: text
      site_dir: public
```

`cover_image` is added only when `<docs_dir>/img/cover.jpg` exists. Deploying is
decided by the reusable workflow, which gates on
`github.event.repository.default_branch` — so the facade works on any repo without
hardcoding `master`/`main`, and test branches build without overwriting the live
site.

Only the `on:` key is quoted. GitHub Actions accepts either spelling, and quoting
it keeps the file readable by YAML 1.1 loaders (PyYAML reads a bare `on:` as the
boolean `True`), which is what the tests in `tests/test_workflow_files.py` and
`tests/test_install.py` load it with.

### The `@v2` tag policy

- The reusable workflow is consumed at a **major ref** (`@v2`; the `v1` tag is
  a legacy tag that predates the workflow — do not reuse it). Input renames,
  default changes, and step restructurings belong to a new major (`@v3`).
- Content repos stay on `@v2` and upgrade deliberately by re-running
  `text-forge install --apply` after the toolkit publishes the tag — the facade is
  generated, so the upgrade is a one-line diff in each repo.
- Only this toolkit repo itself may follow `@main`; content repos should not.

## Grammar jobs and the pi runner

The optional grammar check (`make grammar` in a content repo) runs its prompt
job through [pi](https://pi.dev) — a minimal terminal agent. If pi is missing,
`scripts/pi-run.py` prints install commands instead of a traceback.

Install pi:

```bash
# Linux / Windows (WSL)
curl -fsSL https://pi.dev/install.sh | sh
# macOS (Homebrew)
brew install pi-coding-agent
```

Then point pi at any OpenAI-compatible provider in `~/.pi/agent/models.json`.
House example — Nous Research (Hermes users: the `nous` provider key from the
Hermes config works):

```json
{
  "providers": {
    "nous": {
      "baseUrl": "https://inference-api.nousresearch.com/v1",
      "api": "openai-completions",
      "apiKey": "$NOUS_API_KEY",
      "models": [{ "id": "z-ai/glm-5.3-flash" }]
    }
  }
}
```

`export NOUS_API_KEY=…` in the shell that starts pi is enough — `apiKey` values
support `$NAME`/`${NAME}` env interpolation. Model ids:
https://hermes-agent.nousresearch.com/docs/api/model-catalog.json

No model yet? Build the job without calling one:

```bash
make grammar GRAMMAR_RUNNER=stub
```

## Plugin configuration

```yaml
plugins:
  - text-forge:
      # Editor
      editor_enabled: false
      nobr_emoticons_enabled: true
      video_embeds: true

      # Downloads and AI-readable export
      downloads_enabled: false
      ai_readable_enabled: false

      # EPUB metadata
      epub_title: ""
      epub_subtitle: ""
      epub_author: ""
      epub_identifier: ""
      epub_publisher: ""
      epub_rights: ""

      # UI labels
      source_file_published_title: "Published"

      # Theme integration
      auto_configure_theme: true
```

## Repository map

```text
text-forge/
├── text_forge/                    # Python package
│   ├── install.py                 # Content-repo bootstrap (text-forge install)
│   ├── plugin.py                  # MkDocs plugin
│   ├── build.py                   # Build pipeline
│   ├── cli.py                     # CLI commands
│   └── obsidian/                  # Obsidian-related templates/helpers
├── scripts/
│   ├── mkdocs-combine.py          # Chapter combiner / AI-readable export helper
│   ├── mkdocs_common.py           # Shared MkDocs helpers for scripts
│   ├── wtd-inventory.py           # Source inventory generator
│   ├── hindsight-ingest.py        # Public Hindsight adapter
│   ├── pymdown-pandoc.lua         # Pandoc Lua filter
│   └── process-epub-meta.py       # EPUB metadata processor
├── docs/
│   └── hindsight-memory/          # Example Hermes skill for memory projection
├── mkdocs/
│   ├── overrides/                 # Material theme overrides
│   └── hooks/                     # MkDocs hooks
├── .github/
│   └── workflows/
│       ├── publish.yml            # Reusable workflow (workflow_call) for content repos
│       └── publish-pypi.yml       # PyPI release pipeline
├── epub/                          # EPUB templates and styles
└── tests/                         # Pytest tests
```

## Example projects

- [whattodo](https://github.com/bongiozzo/whattodo) — the WTD / “Жизнь как Текст” source project;
- [Live demo](https://text.sharedgoals.ru/) — published WTD site.

## Development

```bash
git clone https://github.com/shared-goals/text-forge.git
cd text-forge
make install
make test
```

Useful commands:

```bash
make format      # Run Ruff check --fix and Ruff format
make test        # Full pytest suite (includes the editor i18n consistency test)
make release     # Interactive release: bump version, tag, push
```

## Requirements

- Python ≥ 3.11
- Pandoc, for EPUB generation
- MkDocs Material
- Git, for version/date/source metadata

## License

MIT License — see [LICENSE](LICENSE).

## Contributing

Contributions welcome. Please open issues or pull requests at [github.com/shared-goals/text-forge](https://github.com/shared-goals/text-forge).
