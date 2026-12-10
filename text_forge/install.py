"""
Bootstrap a content repository for the text-forge publishing pipeline.

`text-forge install` writes the plumbing a text repo needs — a Pages facade
workflow, a marked Makefile block, and (when missing) an mkdocs config, an EPUB
metadata template and .gitignore lines.  It never touches the text itself.

File classes (the contract the report and the README document):

- GENERATED — owned by text-forge, overwritten on every `--apply`:
  `.github/workflows/publish.yml`, and the Makefile block between the markers
  `# >>> text-forge (generated)` / `# <<< text-forge (generated)`.
- SEED — written only when missing; afterwards the repo owns the file:
  `mkdocs.yml` (except the `- text-forge:` plugins entry, which is upserted),
  `epub/book_meta.yml`, `.gitignore` lines.
- NEVER — everything under docs_dir, plus any author-written Makefile target.

Every function here is pure with respect to the filesystem unless ``apply`` is
true: the default run is a dry run that only reports what would change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# --- File classes -------------------------------------------------------------

GENERATED = "generated"
SEED = "seed"
NEVER = "never"

# --- Per-file actions ---------------------------------------------------------

CREATED = "created"
UPDATED = "updated"
IDENTICAL = "identical"
SKIPPED = "skipped"
CONFLICT = "conflict"

# --- Dry-run status -----------------------------------------------------------

PLANNED = "planned"

DEFAULT_DOCS_DIR = "text"
DEFAULT_CONFIG = "mkdocs.yml"
DEFAULT_SITE_DIR = "public"

WORKFLOW_PATH = ".github/workflows/publish.yml"
BOOK_META_PATH = "epub/book_meta.yml"
MAKEFILE_PATH = "Makefile"
GITIGNORE_PATH = ".gitignore"

MARK_START = "# >>> text-forge (generated)"
MARK_END = "# <<< text-forge (generated)"

# The facade pins the major ref of the reusable workflow: `@v2` is the support
# contract, so a breaking change upstream cannot silently break a content repo.
# (v1 is a legacy tag predating the reusable workflow; the workflow contract starts at v2)
REUSABLE_REF = "shared-goals/text-forge/.github/workflows/publish.yml@v2"

# The gitignore lines a text repo needs for the pipeline outputs.
GITIGNORE_ENTRIES = ("build/", "public/")

# Makefile targets, in the order they are emitted.  Values are single-line
# recipes; `None` means the target is not ours to provide.
MAKE_TARGETS: dict[str, str | None] = {
    "build": "uv run --with sg-text-forge text-forge build",
    "epub": "uv run --with sg-text-forge text-forge epub",
    "serve": "uv run --with sg-text-forge mkdocs serve",
    "clean": "rm -rf build/ public/",
}

# Target names that only make sense once mkdocs.yml exists.
REQUIRES_CONFIG = ("build", "epub", "serve")

# Facade inputs that depend on the repo layout; everything else is fixed.
COVER_IMAGE_SUFFIX = "img/cover.jpg"


@dataclass
class FileReport:
    """One line of the install report: what a file is and what was done to it."""

    path: str
    klass: str
    status: str
    action: str
    note: str = ""
    skipped: tuple[str, ...] = ()

    def render(self) -> str:
        """One human-readable line, e.g. ``updated  Makefile  (block replaced)``."""
        line = f"{self.status:<9} {self.path}"
        if self.skipped:
            line += f"  [{CONFLICT}: {', '.join(self.skipped)}]"
        if self.note:
            line += f"  ({self.note})"
        return line


@dataclass
class InstallReport:
    """Result of an install run, ordered by path for stable output."""

    root: Path
    apply: bool
    docs_dir: str
    files: list[FileReport] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)

    @property
    def by_path(self) -> dict[str, FileReport]:
        return {f.path: f for f in self.files}

    @property
    def conflicts(self) -> tuple[str, ...]:
        """Target names the author already owns (from the Makefile entry)."""
        for entry in self.files:
            if entry.skipped:
                return entry.skipped
        return ()

    @property
    def changed(self) -> bool:
        """True when at least one file would be (or was) written."""
        return any(f.action in (CREATED, UPDATED) for f in self.files)

    def add(
        self,
        path: str,
        klass: str,
        action: str,
        note: str = "",
        skipped: tuple[str, ...] = (),
    ) -> FileReport:
        """Record one file outcome.

        A dry run spells an offered file `planned`; protected content keeps its
        class as the status, because it is never offered for writing.
        """
        status = action if (self.apply or klass == NEVER) else PLANNED
        entry = FileReport(
            path=path,
            klass=klass,
            status=status,
            action=action,
            note=note,
            skipped=skipped,
        )
        self.files.append(entry)
        return entry

    def render(self) -> str:
        """Human-readable report: header, offered files, notes, next steps.

        Protected content is collapsed into a single count so the report stays
        short on a large text repo; `files` keeps every path for tooling.
        """
        header = "DRY RUN" if not self.apply else "APPLIED"
        lines = [f"{header} — text-forge install (docs_dir: {self.docs_dir})", ""]

        protected = [f for f in self.files if f.klass == NEVER]
        lines += [f.render() for f in self.files if f.klass != NEVER]
        if protected:
            lines += ["", f"{NEVER}  {len(protected)} file(s) under {self.docs_dir}/"]

        if self.notes:
            lines += ["", "Notes:"] + [f"  - {n}" for n in self.notes]
        if not self.changed:
            lines += ["", "Nothing to do — all generated files are up to date."]
        if self.next_steps:
            lines += ["", "Next steps:"] + [f"  - {step}" for step in self.next_steps]
        return "\n".join(lines)


def load_yaml(path: Path) -> dict[str, Any]:
    """Load a YAML mapping, tolerating MkDocs custom tags such as ``!ENV``."""
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    class _IgnoreUnknown(yaml.SafeLoader):
        pass

    def _unknown(loader: yaml.SafeLoader, tag: str, node: yaml.Node) -> Any:
        if isinstance(node, yaml.ScalarNode):
            return loader.construct_scalar(node)
        if isinstance(node, yaml.SequenceNode):
            return loader.construct_sequence(node)
        if isinstance(node, yaml.MappingNode):
            return loader.construct_mapping(node)
        return None

    _IgnoreUnknown.add_multi_constructor("!", _unknown)
    with path.open(encoding="utf-8") as fh:
        data = yaml.load(fh, Loader=_IgnoreUnknown)
    return data if isinstance(data, dict) else {}


def discover_nav(docs_dir: Path) -> list[str]:
    """All markdown files under ``docs_dir``, relative to it, in sorted order."""
    if not docs_dir.is_dir():
        return []
    files = [p for p in docs_dir.rglob("*.md") if p.is_file()]
    return sorted(str(p.relative_to(docs_dir)) for p in files)


def workflow_body(docs_dir: str, cover_image: str | None = None) -> str:
    """The generated facade workflow body (deterministic, LF-terminated).

    Built as a data structure and dumped, so indentation can never drift. The
    `on:` key is quoted (see ``_quote_reserved_key``); everything else, including
    `uses:`, stays unquoted.
    """
    with_block: dict[str, str] = {
        "mkdocs_config": DEFAULT_CONFIG,
        "docs_dir": docs_dir,
        "site_dir": DEFAULT_SITE_DIR,
    }
    if cover_image:
        with_block["cover_image"] = cover_image

    document: dict[str, Any] = {
        "name": "publish",
        "on": {  # quoted on output: YAML 1.1 would read the bare key as True
            "push": {},
            "workflow_dispatch": {},
        },
        "permissions": {
            "contents": "read",
            "pages": "write",
            "id-token": "write",
        },
        "concurrency": {"group": "pages", "cancel-in-progress": True},
        "jobs": {"publish": {"uses": REUSABLE_REF, "with": with_block}},
    }

    dumped = yaml.dump(document, sort_keys=False, default_flow_style=False)
    # Empty triggers read better as flow mappings: `push: {}`.
    dumped = dumped.replace(": null", ": {}")
    header = [
        "# Generated by `text-forge install --apply`. Edits will be overwritten.",
        "# The @v2 ref is the text-forge support contract: refresh it by re-running",
        "# `text-forge install --apply` after the toolkit publishes a new major.",
    ]
    body = "\n".join(
        _quote_reserved_key(line) for line in dumped.rstrip("\n").split("\n")
    )
    return "\n".join(header) + "\n" + body + "\n"


# Keys YAML 1.1 reinterprets as booleans; quoting them keeps any PyYAML-based
# reader (including this repo's tests) seeing a string. Everything else stays
# unquoted so the generated file still looks hand-written.
_RESERVED_KEYS = frozenset({"on", "off", "y", "n", "yes", "no"})


def _quote_reserved_key(line: str) -> str:
    """Quote a reserved-looking mapping key: `on:` -> `'on':`."""
    match = re.match(r"^(\s*)([A-Za-z_][A-Za-z0-9_-]*)(:\s.*)?\Z", line)
    if not match:
        return line
    key = match.group(2)
    if key.lower() not in _RESERVED_KEYS:
        return line
    rest = (match.group(3) or ":")[1:]
    return f"{match.group(1)}'{key}':{rest}"


def detect_cover_image(root: Path, docs_dir: str) -> str | None:
    """Relative path of ``<docs_dir>/img/cover.jpg`` when that file exists."""
    cover = root / docs_dir / COVER_IMAGE_SUFFIX
    if cover.is_file():
        return f"{docs_dir}/{COVER_IMAGE_SUFFIX}"
    return None


def makefile_block(targets: dict[str, str | None]) -> list[str]:
    """The generated Makefile block for the given target -> recipe mapping."""
    # Known targets come out in the canonical order; anything else (a target a
    # caller added) follows, sorted, so output stays deterministic.
    ordered = [name for name in MAKE_TARGETS if targets.get(name) is not None]
    ordered += sorted(name for name in targets if name not in MAKE_TARGETS)

    block = [
        MARK_START,
        "# Generated by `text-forge install --apply`; edit outside the markers.",
        "# Deps come from PyPI via uv, so this works without a local checkout.",
        ".PHONY: " + " ".join(ordered),
    ]
    for target in ordered:
        block.append(f"{target}: ## {target} via text-forge")
        block.append(f"\t{targets[target]}")
    block.append(MARK_END)
    return block


_TARGET_LINE = re.compile(r"^(?P<name>[A-Za-z0-9_.\-/ %+]+):(=|:?)")


def _existing_targets(text: str) -> set[str]:
    """Target (or variable) names defined at the top level of a Makefile."""
    found: set[str] = set()
    for line in text.splitlines():
        if not line or line.startswith(("#", "\t")):
            continue
        match = _TARGET_LINE.match(line)
        if match:
            found.update(part.strip() for part in match.group("name").split())
    return {n for n in found if n and not n.startswith(".")}


def _targets_outside_markers(text: str) -> set[str]:
    """Target names defined in the author part of the Makefile."""
    outside: list[str] = []
    in_block = False
    for line in text.splitlines():
        if line.strip() == MARK_START:
            in_block = True
            continue
        if line.strip() == MARK_END:
            in_block = False
            continue
        if not in_block:
            outside.append(line)
    return _existing_targets("\n".join(outside))


def _strip_block(text: str) -> tuple[str, bool]:
    """Remove an existing marker block; returns (text_without_block, found)."""
    lines = text.splitlines()
    if MARK_START in lines and MARK_END in lines:
        start = lines.index(MARK_START)
        end = len(lines) - 1 - lines[::-1].index(MARK_END)
        if end > start:
            kept = lines[:start] + lines[end + 1 :]
            return "\n".join(kept).rstrip("\n"), True
    return text, False


def _clean_authors(authors: str) -> str:
    """Trim blank runs at the end of the author section, keep one newline."""
    return authors.rstrip("\n")


def compose_makefile(existing: str | None, targets: dict[str, str | None]) -> str:
    """Splice the generated block into a Makefile, preserving author content."""
    if not [recipe for recipe in targets.values() if recipe is not None]:
        # Nothing to provide: leave the file exactly as the author wrote it.
        return existing if existing is not None else ""
    block = makefile_block(targets)

    if existing is None:
        header = [
            "# Makefile maintained together with text-forge.",
            "# Run `text-forge install` to refresh the generated block below.",
            "",
        ]
        return "\n".join(header + block) + "\n"

    authors, _found = _strip_block(existing)
    authors = _clean_authors(authors)
    if not authors:
        return "\n".join(block) + "\n"

    # Put the block at the end, separated by a blank line.
    if MARK_START in authors or MARK_END in authors:
        # Unbalanced markers (hand-edited): do not guess where the block ends.
        # Report as-is and leave the file untouched.
        return existing
    return authors + "\n\n" + "\n".join(block) + "\n"


def render_mkdocs_seed(site_name: str, docs_dir: str, nav: list[str]) -> str:
    """A minimal mkdocs.yml with docs_dir, site_dir, plugins and an auto nav."""
    lines = [
        "# Generated by `text-forge install` — edit freely; text-forge only keeps",
        "# the `- text-forge:` entry present in `plugins`.",
        f"site_name: {site_name}",
        "repo_url: ''",
        f"docs_dir: {docs_dir}",
        "site_dir: public",
        "use_directory_urls: true",
        "",
        "nav:",
    ]
    for item in nav:
        lines.append(f"  - {item}")
    lines += ["", "plugins:", "  - search:", "  - text-forge:", ""]
    return "\n".join(lines)


BOOK_META_SEED = """\
# Generated by `text-forge install` — fill in the placeholders; `text-forge epub`
# replaces them from mkdocs.yml / plugin config when they are still empty.
title:
- type: main
  text: [title]
- type: subtitle
  text: [subtitle]
creator:
- role: author
  text: [author]
date: [date]
publisher: [publisher]
rights: [rights]
lang: en
toc-title: Contents
"""


def upsert_plugin_entry(text: str, plugin: str = "text-forge") -> tuple[str, bool]:
    """Ensure ``- <plugin>:`` appears in the mkdocs ``plugins:`` list.

    Returns ``(new_text, changed)``.  Author content — including ``nav:`` — is
    never rewritten: the entry is appended to the existing plugins list, or a
    plugins list is created at the end of the file when there is none.
    """
    entry = f"- {plugin}:"
    lines = text.splitlines()

    # Accept any spelling of the entry that the mkdocs config already carries.
    spellings = (f"- {plugin}:", f"- '{plugin}:'", f'- "{plugin}:"', f"- {plugin}")
    if any(line.strip() in spellings for line in lines):
        return text, False

    plugins_idx = None
    for i, line in enumerate(lines):
        if line.rstrip() == "plugins:":
            plugins_idx = i
            break

    if plugins_idx is None:
        out = _clean_authors(text)
        return out + "\n\nplugins:\n  " + entry + "\n", True

    # Collect the plugins list: consecutive lines that are list items at one
    # indent step below `plugins:` (plus their nested continuation lines).
    indent = None
    end = plugins_idx + 1
    while end < len(lines):
        line = lines[end]
        if not line.strip():
            end += 1
            continue
        leading = len(line) - len(line.lstrip())
        if line.strip().startswith("- "):
            if indent is None:
                indent = leading
            if leading == indent:
                end += 1
                continue
            break
        # Nested key of the previous item, or a comment: still part of the list.
        if leading > (indent if indent is not None else 0):
            end += 1
            continue
        break

    inserted = lines[: plugins_idx + 1] + ["  " + entry] + lines[plugins_idx + 1 :]
    if indent is not None:
        inserted = lines[:end] + ["  " + entry] + lines[end:]
    trailing = "\n" if text.endswith("\n") else ""
    return "\n".join(inserted) + trailing, True


def _plugins_of(config: dict[str, Any]) -> list[Any]:
    plugins = config.get("plugins")
    if plugins is None:
        return []
    if isinstance(plugins, (list, tuple)):
        return list(plugins)
    return [plugins]


def has_plugin(config: dict[str, Any], plugin: str = "text-forge") -> bool:
    """True when the loaded mkdocs config already lists ``plugin``."""
    for entry in _plugins_of(config):
        if isinstance(entry, str) and entry.strip() == plugin:
            return True
        if isinstance(entry, dict) and plugin in entry:
            return True
    return False


def add_gitignore_entries(text: str | None, entries: tuple[str, ...]) -> str:
    """Return ``.gitignore`` text with the missing entries appended.

    Already-covered entries are left untouched, so re-runs are byte-identical.
    """
    lines = (text or "").splitlines()
    present = {line.strip() for line in lines}
    missing = [e for e in entries if e not in present and e.rstrip("/") not in present]
    if not lines:
        return "\n".join(missing or list(entries)) + "\n"
    if not missing:
        return text if text is not None else ""
    return _clean_authors(text or "") + "\n" + "\n".join(missing) + "\n"


def classify(
    root: Path, docs_dir: str = DEFAULT_DOCS_DIR, config_name: str = DEFAULT_CONFIG
) -> dict[str, str]:
    """Map every relevant repo path to its class (generated / seed / never)."""
    classes: dict[str, str] = {
        WORKFLOW_PATH: GENERATED,
        MAKEFILE_PATH: GENERATED,
        config_name: SEED,
        BOOK_META_PATH: SEED,
        GITIGNORE_PATH: SEED,
    }
    docs = root / docs_dir
    if docs.is_dir():
        for path in sorted(docs.rglob("*")):
            if path.is_file():
                classes[str(path.relative_to(root))] = NEVER
    return classes


def install_repo(
    root: Path,
    apply: bool = False,
    docs_dir: str = DEFAULT_DOCS_DIR,
    config_name: str = DEFAULT_CONFIG,
    site_dir: str = DEFAULT_SITE_DIR,
) -> InstallReport:
    """Plan (dry run, default) or perform (--apply) the content-repo bootstrap."""
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"Target directory not found: {root}")

    report = InstallReport(root=root, apply=apply, docs_dir=docs_dir)
    docs = root / docs_dir

    # Docs dir first: without markdown there is nothing to publish.
    nav: list[str] = discover_nav(docs)

    # --- .github/workflows/publish.yml (generated) --------------------------
    cover = detect_cover_image(root, docs_dir)
    wf_path = root / WORKFLOW_PATH
    wf_existing = wf_path.read_text(encoding="utf-8") if wf_path.exists() else None
    wf_text = workflow_body(docs_dir, cover)
    if wf_existing is None:
        report.add(WORKFLOW_PATH, GENERATED, CREATED, "cover" if cover else "")
    else:
        report.add(
            WORKFLOW_PATH,
            GENERATED,
            UPDATED if wf_existing != wf_text else IDENTICAL,
            "cover" if cover else "",
        )
    if apply and wf_text != wf_existing:
        wf_path.parent.mkdir(parents=True, exist_ok=True)
        wf_path.write_text(wf_text, encoding="utf-8")

    # --- Makefile (generated block inside an authored file) -----------------
    makefile_path = root / MAKEFILE_PATH
    existing = (
        makefile_path.read_text(encoding="utf-8") if makefile_path.exists() else None
    )

    targets = dict(MAKE_TARGETS)
    skipped: list[str] = []
    if existing is not None:
        author_targets = _targets_outside_markers(existing)
        for name in sorted(author_targets & set(targets)):
            skipped.append(name)
            targets[name] = None
    if skipped:
        report.notes.append(
            f"{CONFLICT}: Makefile target(s) already written by the author — skipped: "
            + ", ".join(skipped)
        )

    if not docs.is_dir():
        # `text-forge build`/`epub`/`serve` need mkdocs.yml, which cannot be
        # seeded without markdown; `clean` is harmless and stays.
        for name in REQUIRES_CONFIG:
            # Only a missing docs_dir may drop a target; an author conflict is
            # already recorded, so keep the two report buckets clean.
            if targets.get(name) is not None and name not in skipped:
                skipped.append(name)
                targets[name] = None
        report.notes.append(
            f"skipped {docs_dir}/: no markdown found, so no mkdocs.yml seed and "
            "no build/epub/serve targets"
        )

    composed = compose_makefile(existing, targets)
    skipped_tuple = tuple(skipped)
    if composed == "" and existing is None:
        report.add(MAKEFILE_PATH, GENERATED, SKIPPED, "no target to write")
    elif existing is None:
        report.add(
            MAKEFILE_PATH, GENERATED, CREATED, _targets_note(targets), skipped_tuple
        )
        if apply:
            makefile_path.parent.mkdir(parents=True, exist_ok=True)
            makefile_path.write_text(composed, encoding="utf-8")
    else:
        action = UPDATED if composed != existing else IDENTICAL
        note = "block replaced" if action == UPDATED else "block up to date"
        report.add(MAKEFILE_PATH, GENERATED, action, note, skipped_tuple)
        if apply and composed != existing:
            makefile_path.write_text(composed, encoding="utf-8")

    # --- mkdocs.yml (seed + plugin upsert) ------------------------------------
    config_path = root / config_name
    if not docs.is_dir():
        report.add(config_name, SEED, SKIPPED, "docs_dir missing")
    elif not config_path.exists():
        site_name = _site_name(docs)
        seed = render_mkdocs_seed(site_name, docs_dir, nav)
        report.add(config_name, SEED, CREATED, f"nav: {len(nav)} file(s)")
        if apply:
            config_path.write_text(seed, encoding="utf-8")
    else:
        _upsert_config(config_path, config_name, report, apply)

    # --- epub/book_meta.yml (seed) --------------------------------------------
    meta_path = root / BOOK_META_PATH
    if meta_path.exists():
        report.add(BOOK_META_PATH, SEED, IDENTICAL)
    else:
        report.add(BOOK_META_PATH, SEED, CREATED)
        if apply:
            meta_path.parent.mkdir(parents=True, exist_ok=True)
            meta_path.write_text(BOOK_META_SEED, encoding="utf-8")

    # --- .gitignore (seed lines) ---------------------------------------------
    ignore_path = root / GITIGNORE_PATH
    ignore_existing = (
        ignore_path.read_text(encoding="utf-8") if ignore_path.exists() else None
    )
    ignore_text = add_gitignore_entries(ignore_existing, GITIGNORE_ENTRIES)
    if ignore_existing is None:
        report.add(GITIGNORE_PATH, SEED, CREATED, ", ".join(GITIGNORE_ENTRIES))
    elif ignore_text != ignore_existing:
        report.add(GITIGNORE_PATH, SEED, UPDATED, ", ".join(GITIGNORE_ENTRIES))
    else:
        report.add(GITIGNORE_PATH, SEED, IDENTICAL, "entries present")
    if apply and ignore_text != ignore_existing:
        ignore_path.write_text(ignore_text, encoding="utf-8")

    # --- protected content (never touched) -----------------------------------
    for path in sorted(docs.rglob("*")) if docs.is_dir() else []:
        if path.is_file():
            # Status == class here: these files are never offered for writing,
            # in a dry run or with --apply.
            report.add(str(path.relative_to(root)), NEVER, NEVER)

    if not apply:
        report.next_steps.append("Re-run with --apply to write these files")
    else:
        report.next_steps.append("git add the new files, then commit and push")
        report.next_steps.append(
            f"Enable GitHub Pages (Settings → Pages → Source: GitHub Actions) "
            f"so pushes to the default branch deploy {site_dir}/"
        )
    report.files.sort(key=lambda f: f.path)
    return report


def _upsert_config(
    config_path: Path, config_name: str, report: InstallReport, apply: bool
) -> None:
    """Seed-existing mkdocs.yml: only the plugins entry may change."""
    before = config_path.read_text(encoding="utf-8")
    try:
        config = load_yaml(config_path)
    except (yaml.YAMLError, OSError) as exc:  # unreadable config: never rewrite it
        report.add(config_name, SEED, SKIPPED, f"unparsable: {exc}")
        return

    if has_plugin(config):
        report.add(config_name, SEED, IDENTICAL, "text-forge plugin present")
        return

    after, changed = upsert_plugin_entry(before)
    if not changed or after == before:
        report.add(config_name, SEED, IDENTICAL, "text-forge plugin present")
        return
    report.add(config_name, SEED, UPDATED, "added - text-forge to plugins")
    if apply:
        config_path.write_text(after, encoding="utf-8")


def _targets_note(targets: dict[str, str | None]) -> str:
    """Short note listing what the generated block provides."""
    provided = [name for name, recipe in targets.items() if recipe is not None]
    return ", ".join(provided)


def _site_name(docs: Path) -> str:
    """Derive a site name from the first H1 in the text, else the dir name."""
    first = docs / "index.md"
    if first.is_file():
        for line in first.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("# "):
                return line[2:].strip()
    return docs.parent.name.replace("-", " ").title() or "Text"
