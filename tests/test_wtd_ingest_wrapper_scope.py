"""Tests for the scope grammar of the WTD -> Hindsight wrapper.

Two layers, because the grammar is enforced in two places:

  * parse_scope() — the rule itself: which flag combinations name a scope;
  * main() — that a refusal happens before any I/O, and that --scope prints the
    grammar.

Mutually exclusive groups are deliberately not used. --chapter with --section is
legal while --section alone is not, and argparse has no rule for a flag that is
both a group member and dependent on another member; emulating one with
g._group_actions makes groups nest and the parser then refuses the legal call.
See the SCOPE block in the script.
"""

from __future__ import annotations

import importlib.util
import pathlib
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "hindsight-wtd-ingest-wrapper.py"


def _load():
    sys.path.insert(0, str(SCRIPT_PATH.parent))
    try:
        spec = importlib.util.spec_from_file_location("wtd_wrapper_scope", SCRIPT_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.pop(0)


w = _load()


def ns(**overrides):
    """A namespace built by the real parser, then overridden per case.

    Built from build_arg_parser() rather than hand-made so a flag renamed or
    dropped in the parser shows up here as a failure, instead of the grammar
    quietly checking a field the CLI no longer has.
    """
    argv = ["--root", "/w"]
    for key, value in overrides.items():
        if key == "all":
            argv.append("--all")
        else:
            argv += [f"--{key}", str(value)]
    parsed = w.build_arg_parser().parse_args(argv)
    return parsed


class TestScopeGrammar:
    @pytest.mark.parametrize(
        "kwargs,expected",
        [
            ({}, ("default", None)),
            ({"all": True}, ("all", None)),
            ({"chapter": "p2-200-text"}, ("chapter", "p2-200-text")),
            ({"chapter": "p2-200-text", "section": "ux"}, ("chapter", "p2-200-text")),
            ({"commit": "1234567"}, ("commit", "1234567")),
            ({"since": "HEAD~3"}, ("since", "HEAD~3")),
            ({"after": "HEAD~3"}, ("after", "HEAD~3")),
        ],
    )
    def test_each_scope_line_names_its_scope(self, kwargs, expected):
        assert w.parse_scope(ns(**kwargs)) == expected

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"all": True, "chapter": "c"},
            {"all": True, "commit": "1234567"},
            {"all": True, "since": "HEAD~3"},
            {"all": True, "after": "HEAD~3"},
            {"chapter": "c", "commit": "1234567"},
            {"chapter": "c", "since": "HEAD~3"},
            {"chapter": "c", "after": "HEAD~3"},
            {"section": "ux", "commit": "1234567"},
            {"section": "ux", "since": "HEAD~3"},
            {"section": "ux", "after": "HEAD~3"},
            {"commit": "a", "since": "b"},
            {"commit": "a", "after": "c"},
            {"since": "a", "after": "b"},
            {"all": True, "chapter": "c", "section": "ux"},
            {"commit": "a", "since": "b", "after": "c"},
        ],
    )
    def test_two_scopes_are_refused(self, kwargs):
        """Every cross-scope pair — including pairs argparse would let through."""
        with pytest.raises(w.ScopeError) as exc:
            w.parse_scope(ns(**kwargs))
        assert "more than one scope" in str(exc.value)
        assert exc.value.exit_code == 1

    def test_bare_section_is_refused_not_dropped(self):
        """Dropping --section would ingest a whole chapter behind a narrowing flag."""
        with pytest.raises(w.ScopeError) as exc:
            w.parse_scope(ns(section="digital_format_freedom"))
        assert "--section needs --chapter" in str(exc.value)

    def test_refusal_carries_the_grammar(self):
        """The fix is readable in the terminal, not something to look up."""
        with pytest.raises(w.ScopeError) as exc:
            w.parse_scope(ns(all=True, chapter="c"))
        text = str(exc.value)
        assert "exactly one of" in text
        for flag in (
            "--all",
            "--chapter",
            "--section",
            "--commit",
            "--since",
            "--after",
        ):
            assert flag in text

    def test_chapter_with_section_keeps_both(self):
        """The one combination a mutually exclusive group would have refused."""
        assert w.parse_scope(ns(chapter="p2-200-text", section="ux")) == (
            "chapter",
            "p2-200-text",
        )

    def test_scope_lines_cover_every_scope_flag(self):
        """A scope flag missing from SCOPE_LINES would be accepted silently."""
        destinations = {dest for _, dest in w.SCOPE_LINES}
        for flag in ("all", "chapter", "commit", "since", "after"):
            assert flag in destinations, f"--{flag} is not governed by the grammar"
        assert "section" not in destinations  # narrowing filter, checked separately


class TestScopeFlag:
    def test_scope_prints_grammar_and_exits_zero(self, tmp_path):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--root", str(tmp_path), "--scope"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert "exactly one of" in proc.stdout

    def test_two_scopes_refused_before_the_api_is_asked(self, tmp_path):
        """An unreachable API must not be reported for a caller-side mistake."""
        root = tmp_path / "wtd"
        (root / "docs" / "02-parts" / "part-2").mkdir(parents=True)
        (root / "mkdocs.yml").write_text("nav:\n  - [p2](02-parts/part-2/p2-1-x.md)\n")
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_PATH),
                "--root",
                str(root),
                "--api-url",
                "http://127.0.0.1:1/",
                "--all",
                "--after",
                "HEAD~3",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 1
        assert "more than one scope" in proc.stderr
        # The grammar refused the command; the API was never consulted, so no
        # "Default scope: --after <commit>" line was printed either.
        assert "Default scope" not in proc.stderr
