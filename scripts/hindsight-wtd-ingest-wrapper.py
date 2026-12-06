#!/usr/bin/env python3
"""Canonical wrapper for WTD -> Hindsight ingestion.

This script orchestrates:
- `wtd-inventory.py` to build inventory JSON from MkDocs content
- `hindsight-ingest.py` to preview or ingest that inventory into Hindsight

It is designed to live in the text-forge repo so downstream wrappers can
delegate to one canonical implementation.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from hindsight_common import (
    WTD_BASE_TAGS,
    ensure_no_proxy,
    latest_document,
    section_matches,
)
from wtd_sections_common import anchored_headings

DEFAULT_TEXT_FORGE = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_API_URL = "http://localhost:8889"
DEFAULT_BANK = "hermes"
DEFAULT_STRATEGY = "wtd-primary"
UV_CANDIDATE_PATHS = (
    pathlib.Path("/opt/homebrew/bin/uv"),
    pathlib.Path("/usr/local/bin/uv"),
)
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def chapter_from_text_path(path: str) -> str | None:
    """Map a repo-relative `text/...*.md` path to its inventory chapter slug.

    Must agree with `slug_for_path()` in wtd-inventory.py: the slug is the
    docs-relative path minus `.md`, so subfolders are kept (`books/abe-x`).
    """
    if not path.startswith("text/") or not path.endswith(".md"):
        return None
    return path.removeprefix("text/").removesuffix(".md")


def last_ingest_document(
    api_url: str, bank: str
) -> tuple[dict | None, Exception | None]:
    try:
        return latest_document(api_url, bank, WTD_BASE_TAGS), None
    except (RuntimeError, OSError) as exc:
        return None, exc


def print_last_ingest(doc: dict | None, error: Exception | None) -> None:
    if error is not None:
        print(f"Last ingest: unavailable ({error})")
        return
    if not doc:
        print(f"Last ingest: no documents tagged {'+'.join(WTD_BASE_TAGS)}")
        return
    meta = doc.get("document_metadata") or {}
    print(
        "Last ingest: "
        f"updated_at={doc.get('updated_at', 'unknown')} "
        f"commit={meta.get('commit', 'unknown')} "
        f"document={doc.get('id', 'unknown')}"
    )
    for label, key in (
        ("chapter", "chapter"),
        ("section", "section_uid"),
        ("status", "status"),
        ("changed_at", "changed_at"),
    ):
        if meta.get(key):
            print(f"  {label}: {meta[key]}")


def changed_line_ranges(
    repo_root: pathlib.Path, before: str, after: str, rel_path: str
) -> list[tuple[int, int]]:
    cmd = [
        "git",
        "-C",
        str(repo_root),
        "diff",
        "--unified=0",
        "--no-color",
        before,
        after,
        "--",
        rel_path,
    ]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    ranges: list[tuple[int, int]] = []
    for line in result.stdout.splitlines():
        match = HUNK_RE.match(line)
        if not match:
            continue
        start = int(match.group(1))
        count = int(match.group(2) or "1")
        if count <= 0:
            continue
        end = start + count - 1
        ranges.append((start, end))
    return ranges


def section_ranges(lines: list[str]) -> list[tuple[str, int, int]]:
    headings = anchored_headings(lines)
    if not headings:
        return []
    out: list[tuple[str, int, int]] = []
    for index, (line_no, _lvl, _heading, anchor) in enumerate(headings):
        next_line = (
            headings[index + 1][0] if index + 1 < len(headings) else len(lines) + 1
        )
        end_line = max(line_no, next_line - 1)
        out.append((anchor, line_no, end_line))
    return out


def ranges_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start <= b_end and b_start <= a_end


def target_has_content(
    inv: dict[str, object], chapter: str, section: str | None
) -> bool:
    """Whether one (chapter, section) target would yield at least one chunk.

    Mirrors the selection logic of `hindsight-ingest.py`: the chapter must exist
    in the inventory, a section filter must match a section by `section_uid` or
    `anchor` (`section_matches`), and that section's text must be non-empty
    (`chunk_text` drops blank text). Uses `Any` for the inventory dict to keep
    the nested dynamic access readable.
    """
    chapters: Any = inv.get("chapters") or []
    for chapter_entry in chapters:
        if str(chapter_entry.get("chapter", "")) != chapter:
            continue
        for sec in chapter_entry.get("sections") or []:
            if not section_matches(sec, section):
                continue
            if str(sec.get("text", "")).strip():
                return True
        return False
    return False


def filter_targets(
    inv: dict[str, object], targets: list[tuple[str, str | None]]
) -> tuple[list[tuple[str, str | None]], int]:
    """Split planned ingest targets into (kept, dropped_count).

    Targets that cannot produce any chunk (unknown chapter, chapter without
    sections, section filter matching nothing, blank section text) are dropped
    so the ingest loop does not spawn a subprocess per empty target. Order of
    the kept targets is preserved.
    """
    kept: list[tuple[str, str | None]] = []
    dropped = 0
    for chapter, section in targets:
        if target_has_content(inv, chapter, section):
            kept.append((chapter, section))
        else:
            dropped += 1
    return kept, dropped


def build_diff_plan(
    repo_root: pathlib.Path, before: str, after: str
) -> dict[str, object]:
    files_cmd = [
        "git",
        "-C",
        str(repo_root),
        "diff",
        "--name-only",
        before,
        after,
        "--",
        "text/*.md",
    ]
    files_result = subprocess.run(files_cmd, check=True, capture_output=True, text=True)
    changed_files = [p.strip() for p in files_result.stdout.splitlines() if p.strip()]

    sections: list[dict[str, str]] = []
    fallback_chapters: set[str] = set()

    for rel_path in changed_files:
        chapter = chapter_from_text_path(rel_path)
        if not chapter:
            continue
        source = repo_root / rel_path
        if not source.exists():
            fallback_chapters.add(chapter)
            continue

        diff_ranges = changed_line_ranges(repo_root, before, after, rel_path)
        lines = source.read_text(encoding="utf-8").splitlines()
        spans = section_ranges(lines)
        if not spans:
            fallback_chapters.add(chapter)
            continue

        matched: set[str] = set()
        for start, end in diff_ranges:
            for anchor, sec_start, sec_end in spans:
                if ranges_overlap(start, end, sec_start, sec_end):
                    matched.add(anchor)

        if matched:
            for anchor in sorted(matched):
                sections.append(
                    {"chapter": chapter, "section": anchor, "source_path": rel_path}
                )
        if not matched:
            fallback_chapters.add(chapter)

    return {
        "before": before,
        "after": after,
        "changed_files": changed_files,
        "sections": sections,
        "fallback_chapters": sorted(fallback_chapters),
    }


def resolve_diff_range(
    repo_root: pathlib.Path,
    commit: str | None,
    since: str | None = None,
    after: str | None = None,
) -> tuple[str, str] | None:
    def rev_parse(rev: str) -> str:
        return subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", rev], text=True
        ).strip()

    def parent_of(rev: str) -> str:
        try:
            return rev_parse(f"{rev}^")
        except subprocess.CalledProcessError:
            return rev

    if after:
        return rev_parse(f"{after}^{{commit}}"), rev_parse("HEAD")
    if since:
        return parent_of(rev_parse(f"{since}^{{commit}}")), rev_parse("HEAD")
    if commit:
        commit_sha = rev_parse(f"{commit}^{{commit}}")
        return parent_of(commit_sha), commit_sha
    return None


def python_runner_for_text_forge(text_forge: pathlib.Path) -> tuple[list[str], str]:
    """Return command prefix for running text-forge scripts.

    Prefer uv when present; otherwise use repo-local venv python if available.
    """
    override = os.environ.get("UV_BIN", "").strip()
    if override:
        p = pathlib.Path(override).expanduser()
        if p.exists() and p.is_file() and os.access(p, os.X_OK):
            return [str(p), "run", "python"], "uv"

    uv_bin = shutil.which("uv")
    if uv_bin:
        return [uv_bin, "run", "python"], "uv"

    for candidate in UV_CANDIDATE_PATHS:
        if candidate.exists() and candidate.is_file() and os.access(candidate, os.X_OK):
            return [str(candidate), "run", "python"], "uv"

    venv_python = text_forge / ".venv" / "bin" / "python"
    if venv_python.exists():
        return [str(venv_python)], "venv"
    legacy_venv_python = text_forge / "venv" / "bin" / "python"
    if legacy_venv_python.exists():
        return [str(legacy_venv_python)], "legacy_venv"
    return [sys.executable], "system_python"


def run(
    cmd: list[str],
    *,
    cwd: pathlib.Path | None = None,
    stdout=None,
    quiet: bool = False,
) -> None:
    if not quiet:
        printable = " ".join(cmd)
        if cwd:
            print(f"$ (cd {cwd} && {printable})")
        else:
            print(f"$ {printable}")
    env = os.environ.copy()
    env.pop("VIRTUAL_ENV", None)
    subprocess.run(cmd, cwd=cwd, check=True, stdout=stdout, env=env)


def build_arg_parser() -> argparse.ArgumentParser:
    """Build the wrapper's CLI.

    Scope flags are ordinary options -- no mutually exclusive groups: the grammar
    needs a flag that is both combinable (--chapter) and dependent (--section),
    and argparse has no rule for that. The shape is
    enforced by parse_scope(), which is also what --scope prints.
    """
    parser = argparse.ArgumentParser(
        description="WTD inventory -> Hindsight wrapper using text-forge scripts",
        epilog=SCOPE_GRAMMAR,
    )
    parser.add_argument("--text-forge", type=pathlib.Path, default=DEFAULT_TEXT_FORGE)
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        required=True,
        help="WTD repository root containing mkdocs.yml",
    )
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--bank", default=DEFAULT_BANK)
    parser.add_argument("--strategy", default=DEFAULT_STRATEGY)
    parser.add_argument("--chapter", help="Scope: one chapter slug, e.g. p2-200-text")
    parser.add_argument(
        "--section", help="Scope: narrow --chapter to one section_uid or anchor"
    )
    parser.add_argument("--commit", help="Scope: one commit (parent..commit)")
    parser.add_argument("--since", help="Scope: from this ref (inclusive) through HEAD")
    parser.add_argument(
        "--after", help="Scope: after this ref (exclusive) through HEAD"
    )
    parser.add_argument(
        "--all", action="store_true", help="Scope: whole corpus (rare full reingest)"
    )
    parser.add_argument(
        "--scope", action="store_true", help="Print the scope grammar and exit"
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="Only print computed section/chapter plan",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Chunk limit (default: all)"
    )
    parser.add_argument(
        "--summary", action="store_true", help="Print inventory summary before ingest"
    )
    parser.add_argument(
        "--no-drafts", action="store_true", help="Exclude draft chapters from inventory"
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Actually ingest memories (default is preview)",
    )
    parser.add_argument(
        "--batch-size", type=int, default=25, help="Items per retain request"
    )
    parser.add_argument(
        "--update-mode",
        choices=["replace", "append"],
        default="replace",
        help="Document update policy",
    )
    parser.add_argument(
        "--delta", action="store_true", help="Alias for --update-mode append"
    )
    return parser


#: ---------------------------------------------------------------------------
#: Scope
#:
#: One scope per invocation, and one scope is exactly one of:
#:
#:     --all                                whole corpus
#:     --chapter SLUG                     one chapter
#:     --chapter SLUG --section UID      that chapter, narrowed to one section
#:     --commit SHA | --since REF | --after REF
#:                                          one commit range, from a ref you name
#:     (nothing)                          changed since the last ingested commit
#:
#: argparse cannot state this grammar. A mutually exclusive group only says "these
#: must not appear together"; but --chapter with --section must appear *together*
#: while --section alone must not. One flag cannot be both a group member and
#: dependent on another member, and emulating that with group internals
#: (g._group_actions.append) nests groups inside each other, after which
#: argparse's conflict check refuses the legal call -- refusing correct work is
#: worse than accepting incorrect work. So the shape is checked by hand, in
#: parse_scope(), one pass over SCOPE_LINES, printed for anyone who forgot it.
#: ---------------------------------------------------------------------------


class ScopeError(Exception):
    """A scope combination that names nothing coherent. Carries the exit code."""

    def __init__(self, message: str, exit_code: int = 1) -> None:
        super().__init__(message)
        self.exit_code = exit_code


SCOPE_GRAMMAR = (
    "scope: exactly one of\n"
    "  --scope                            print this list and exit\n"
    "  --all                              whole corpus (nothing else with it)\n"
    "  --chapter SLUG                     one chapter\n"
    "  --chapter SLUG --section UID       that chapter, narrowed to one section\n"
    "  --commit SHA                       one commit (its parent..the commit)\n"
    "  --since REF                        from REF through HEAD, REF included\n"
    "  --after REF                        from REF through HEAD, REF excluded\n"
    "  (no scope flag)                    changed since the last ingested commit\n"
)

#: (scope name, the flag that opens it). The three range flags stay three lines:
#: they differ in where the range starts (inclusive ref / exclusive ref / a
#: commit's own parent), and main() passes that name on to the diff.
SCOPE_LINES: tuple[tuple[str, str], ...] = (
    ("all", "all"),
    ("chapter", "chapter"),
    ("commit", "commit"),
    ("since", "since"),
    ("after", "after"),
)


def _is_set(args: argparse.Namespace, dest: str) -> bool:
    """Whether a scope flag was given.

    `False` and `None` both mean "not given", which is what lets one predicate
    serve boolean scope flags (--all) and value-taking ones (--chapter, --after).
    """
    value = getattr(args, dest, None)
    return value is not None and value is not False


def parse_scope(args: argparse.Namespace) -> tuple[str, str | None]:
    """Read the scope out of parsed args, or raise ScopeError.

    Checked after parsing, not by parser rules (see the Scope block above): the whole
    grammar in one readable pass, next to the flags it governs.

    One scope line is lit by its opening flag; --chapter may additionally carry
    --section, which narrows the chapter and is not a scope of its own. Any other
    combination is refused, with the grammar printed beside the refusal so the fix
    is readable in the terminal.
    """
    # (does this scope line light up, value to report). Table entries, so a scope
    # added later is one row here plus its flag in SCOPE_LINES.
    lines = []
    for name, dest in SCOPE_LINES:
        value = getattr(args, dest, None)
        if name == "all":
            lit = bool(value)
        else:
            lit = value is not None
        lines.append((name, lit, value))

    lit = [(name, value) for name, lit, value in lines if lit]
    section = getattr(args, "section", None)

    if section is not None:
        # --section is legal with exactly one scope, --chapter, and it narrows it.
        # Checked first: with a chapter beside it the pair is one scope, which a
        # count alone would misread as two; with nothing beside it, silently
        # dropping the flag would ingest a whole chapter behind a flag that reads
        # like it picked one section of one.
        if lit and lit[0][0] == "chapter":
            pass  # the legal pair: chapter scope, narrowed by --section
        elif not lit:
            raise ScopeError("scope: --section needs --chapter\n" + SCOPE_GRAMMAR)
        else:
            raise ScopeError(_scope_message([name for name, _ in lit], True))
    if len(lit) > 1:
        raise ScopeError(_scope_message([name for name, _ in lit], False))
    if not lit:
        return ("default", None)
    name, value = lit[0]
    return (name, None if name == "all" else str(value))


def _scope_message(names: list[str], section: bool) -> str:
    """A refusal that names the given flags, so no one has to guess which to drop."""
    offenders = ", ".join(f"--{name}" for name in names)
    if section:
        offenders += " (and --section, which narrows --chapter only)"
    return f"scope: {offenders} are more than one scope\n" + SCOPE_GRAMMAR


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True, write_through=True)

    parser = build_arg_parser()
    args = parser.parse_args()
    if args.scope:
        print(SCOPE_GRAMMAR)
        return 0

    # The grammar is checked before any client is built or any file is read: an
    # ambiguous scope is a mistake in the command, and discovering it after
    # connecting to Hindsight would make a caller-side error look like a server
    # problem.
    try:
        scope, _scope_value = parse_scope(args)
    except ScopeError as exc:
        print(str(exc), file=sys.stderr)
        return exc.exit_code

    ensure_no_proxy()

    text_forge = args.text_forge.expanduser().resolve()
    wtd_root = args.root.expanduser().resolve()
    inventory_script = text_forge / "scripts" / "wtd-inventory.py"
    ingest_script = text_forge / "scripts" / "hindsight-ingest.py"
    config = wtd_root / "mkdocs.yml"

    missing = [p for p in [inventory_script, ingest_script, config] if not p.exists()]
    if missing:
        print("ERROR: required file not found:", file=sys.stderr)
        for path in missing:
            print(f"  - {path}", file=sys.stderr)
        return 1

    include_drafts = not args.no_drafts
    py_cmd, runtime_mode = python_runner_for_text_forge(text_forge)
    print(f"Runtime mode: {runtime_mode}")
    last_doc, last_err = last_ingest_document(args.api_url, args.bank)
    print_last_ingest(last_doc, last_err)

    # Scope shape was established by parse_scope() above, before any I/O. The
    # default scope still needs the API: HEAD~1..HEAD is only meaningful once the
    # last ingested commit is known, which is the one fact the caller cannot name.
    auto_scope = False
    if scope == "default":
        # Default scope: everything after the last ingested commit.
        if last_err is not None:
            print(
                "ERROR: last ingest unknown; pass a scope explicitly (e.g. --after <ref>)",
                file=sys.stderr,
            )
            return 1
        last_commit = ((last_doc or {}).get("document_metadata") or {}).get("commit")
        if not last_commit:
            print(
                "ERROR: no previous ingest found; run with --all for the first ingest",
                file=sys.stderr,
            )
            return 1
        args.after = str(last_commit)
        scope, _value = "after", str(last_commit)
        auto_scope = True
        print(f"Default scope: --after {args.after} (last ingested commit)")

    diff_range = None
    if args.commit or args.since or args.after:
        scope_ref = args.commit or args.since or args.after
        try:
            diff_range = resolve_diff_range(
                wtd_root, args.commit, args.since, args.after
            )
        except subprocess.CalledProcessError:
            print(
                f"ERROR: cannot resolve ref {scope_ref!r}; pass an explicit --after <ref>",
                file=sys.stderr,
            )
            return 1
    if diff_range and (args.chapter or args.section):
        print(
            "ERROR: commit range cannot be combined with --chapter/--section",
            file=sys.stderr,
        )
        return 1

    sections_plan: list[tuple[str, str]] = []
    fallback_chapters: list[str] = []
    if diff_range:
        before, after = diff_range
        plan = build_diff_plan(wtd_root, before, after)
        print(
            "Diff plan: "
            f"files={len(plan['changed_files'])}, "
            f"sections={len(plan['sections'])}, "
            f"chapter_fallback={len(plan['fallback_chapters'])}"
        )
        sections_plan = [
            (entry["chapter"], entry["section"]) for entry in plan["sections"]
        ]  # type: ignore[index]
        fallback_chapters = list(plan["fallback_chapters"])  # type: ignore[arg-type]
        if args.plan_only:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
            return 0
        if not sections_plan and not fallback_chapters:
            print(f"No changes in text/*.md for range {before[:12]}..{after[:12]}")
            return 0

    targets: list[tuple[str, str | None]] = []
    if sections_plan or fallback_chapters:
        targets.extend((chapter, section) for chapter, section in sections_plan)
        targets.extend((chapter, None) for chapter in fallback_chapters)
    elif args.chapter:
        targets.append((args.chapter, args.section))
    brief = len(targets) > 1

    inventory_base = [*py_cmd, str(inventory_script), "--config", str(config)]
    if include_drafts:
        inventory_base.append("--include-drafts")

    if args.summary:
        run(inventory_base + ["--format", "summary"], cwd=text_forge)
        print()

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        inventory_path = pathlib.Path(f.name)

    try:
        with inventory_path.open("w", encoding="utf-8") as out:
            run(
                inventory_base + ["--format", "json"],
                cwd=text_forge,
                stdout=out,
                quiet=brief,
            )

        inv: dict[str, Any] = {}
        dropped_empty = 0
        if targets:
            # Both the diff-plan targets and the explicit --chapter/--section
            # targets go through the same empty-target filter.
            inv = json.loads(inventory_path.read_text(encoding="utf-8"))
            filtered_targets, dropped_empty = filter_targets(inv, targets)
            if not filtered_targets:
                print("No targets with content; nothing to do.")
                return 0
            targets = filtered_targets

        base_ingest_cmd = [
            *py_cmd,
            str(ingest_script),
            "--inventory",
            str(inventory_path),
            "--api-url",
            args.api_url,
            "--bank",
            args.bank,
            "--strategy",
            args.strategy,
        ]
        if args.yes:
            base_ingest_cmd.append("--yes")
        else:
            base_ingest_cmd.append("--dry-run")
        if args.limit is not None:
            base_ingest_cmd.extend(["--limit", str(args.limit)])
        base_ingest_cmd.extend(["--batch-size", str(args.batch_size)])
        base_ingest_cmd.extend(["--update-mode", args.update_mode])
        if args.delta:
            base_ingest_cmd.append("--delta")

        if not targets:
            run(base_ingest_cmd, cwd=text_forge)
        else:
            if brief:
                print(
                    f"\nInventory commit: {inv.get('commit')} ({inv.get('commit_date')})"
                )
                print(f"API: {args.api_url}, bank: {args.bank}")
                print(f"Mode: {'live ingest' if args.yes else 'preview'}")
                if dropped_empty:
                    print(
                        f"\nTargets ({len(targets)} shown, {dropped_empty} empty filtered):"
                    )
                else:
                    print(f"\nTargets ({len(targets)}):")
                for chapter, section in targets[:20]:
                    print(f"  {chapter}" + (f" #{section}" if section else ""))
                if len(targets) > 20:
                    print(f"  … and {len(targets) - 20} more")
                base_ingest_cmd.append("--brief")
            for chapter, section in targets:
                ingest_cmd = [*base_ingest_cmd, "--chapter", chapter]
                if section:
                    ingest_cmd.extend(["--section", section])
                run(ingest_cmd, cwd=text_forge, quiet=brief)
        if not args.yes:
            print("\nPreview only — no writes performed.")
            if auto_scope:
                hint = "make ingest"
            elif args.chapter:
                hint = f"make ingest CHAPTER={args.chapter}"
                if args.section:
                    hint += f" SECTION={args.section}"
            elif args.commit:
                hint = f"make ingest COMMIT={args.commit}"
            elif args.since:
                hint = f"make ingest SINCE={args.since}"
            elif args.after:
                hint = f"make ingest AFTER={args.after}"
            else:
                hint = "make ingest FULL=yes"
            print(f"To apply: {hint} APPLY=yes")
    finally:
        try:
            inventory_path.unlink()
        except FileNotFoundError:
            pass

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        raise SystemExit(0)
