"""Scope-grammar contract shared by the wrapper CLI and the workplace Makefile.

`make ingest` in a content repo passes scope flags it built from make variables;
the wrapper is the single place that knows which combinations mean anything. This
file pins that contract in words and in exit codes, so a change to either side
shows up here instead of in a user's ingest run.

Two shapes are asserted:

  * refusal: more than one scope, or --section with no chapter to narrow — exit 1
    with the grammar printed on stderr;
  * --scope: exit 0, grammar on stdout, no repository and no server needed.

`--section` is deliberately not a scope: it narrows --chapter, and argparse has no
rule for a flag that is both combinable and dependent, which is why the grammar is
checked by hand in the wrapper rather than by mutually exclusive groups.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "hindsight-wtd-ingest-wrapper.py"

#: The grammar, in the words the CLI prints: every scope the wrapper recognises,
#: named line by line. Kept as substrings rather than one blob so a reworded line
#: fails loudly instead of drifting away from what the workplace docs describe --
#: a refused `make ingest` answers with this grammar, so the words are part of
#: the contract a content repo's user reads.
GRAMMAR_LINES = (
    "scope: exactly one of",
    "--all",
    "--chapter SLUG",
    "--chapter SLUG --section UID",
    "--commit SHA",
    "--since REF",
    "--after REF",
    "(no scope flag)",
)

#: Two-scope combinations, as the flag pairs a user can actually type.
ILLEGAL_PAIRS = (
    ("--all", "--chapter", "c"),
    ("--all", "--after", "HEAD~3"),
    ("--all", "--since", "HEAD~3"),
    ("--all", "--commit", "1234567"),
    ("--chapter", "c", "--after", "HEAD~3"),
    ("--chapter", "c", "--since", "HEAD~3"),
    ("--chapter", "c", "--commit", "1234567"),
    ("--commit", "1234567", "--since", "HEAD~3"),
    ("--commit", "1234567", "--after", "HEAD~3"),
    ("--since", "HEAD~3", "--after", "HEAD~2"),
)


#: Lines the wrapper prints only after the grammar accepts the command, when it
#: reports runtime facts (interpreter mode, the last ingested commit). Their
#: absence is what proves the refusal happened on the grammar rather than on the
#: unreachable API. The grammar's own closing line mentions "the last ingested
#: commit", so that phrase is not usable as a marker and is excluded: a refusal
#: prints the grammar first, and the grammar is not a runtime fact.
RUNTIME_MARKERS = ("Runtime mode:", "Default scope:")


def run_wrapper(
    *argv: str, root: pathlib.Path | None = None
) -> subprocess.CompletedProcess:
    """Run the wrapper in this checkout, with an unroutable API URL.

    The unroutable port is the control: a command refused for its scope never
    reaches the network and never prints a runtime line, so a caller-side mistake
    cannot be reported as a server problem.
    """
    args = [
        sys.executable,
        str(SCRIPT_PATH),
        "--root",
        str(root or REPO_ROOT),
        "--api-url",
        "http://127.0.0.1:1/",
    ]
    args.extend(argv)
    return subprocess.run(args, capture_output=True, text=True, check=False)


class TestRefusals:
    @pytest.mark.parametrize("argv", ILLEGAL_PAIRS)
    def test_two_scopes_refused_with_grammar(self, argv):
        proc = run_wrapper(*argv)
        assert proc.returncode == 1
        assert "more than one scope" in proc.stderr
        for line in GRAMMAR_LINES:
            assert line in proc.stderr
        # Nothing after the grammar: no runtime header, no server chatter.
        assert not [m for m in RUNTIME_MARKERS if m in proc.stdout + proc.stderr]

    def test_section_without_chapter_refused(self):
        proc = run_wrapper("--section", "word")
        assert proc.returncode == 1
        assert "--section needs --chapter" in proc.stderr

    def test_section_beside_a_range_refused_as_scope_conflict(self):
        """--section beside a range names two things; the count is the news."""
        proc = run_wrapper("--after", "HEAD~3", "--section", "word")
        assert proc.returncode == 1
        assert "more than one scope" in proc.stderr
        assert "--section" in proc.stderr

    @pytest.mark.parametrize(
        "argv",
        [
            ("--all",),
            ("--chapter", "p2-200-text"),
            ("--chapter", "p2-200-text", "--section", "word"),
            ("--after", "HEAD~3"),
            ("--since", "HEAD~3"),
            ("--commit", "1234567"),
            (),
        ],
    )
    def test_legal_scopes_are_not_refused_by_the_grammar(self, argv):
        """Legal scopes fail later (no server) or succeed — never on the grammar."""
        proc = run_wrapper(*argv)
        assert "more than one scope" not in proc.stderr
        assert "--section needs --chapter" not in proc.stderr


class TestScopeFlag:
    def test_scope_flag_prints_grammar_without_needing_a_repo(self, tmp_path):
        proc = run_wrapper("--scope", root=tmp_path)
        assert proc.returncode == 0, proc.stderr
        for line in GRAMMAR_LINES:
            assert line in proc.stdout

    def test_grammar_is_also_in_help(self):
        """Findable before a failure: --help carries the same text as --scope."""
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--root", str(REPO_ROOT), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0
        assert "scope: exactly one of" in proc.stdout
