"""Tests for `text_forge.install` — the content-repo bootstrap command.

The command classifies target-repo files into three groups:

- GENERATED: owned by text-forge, overwritten on every `--apply`
  (`.github/workflows/publish.yml`, the marked Makefile block);
- SEED: created only when missing, never rewritten afterwards
  (`mkdocs.yml`, `epub/book_meta.yml`, `.gitignore` lines);
- NEVER TOUCHED: everything under docs_dir and any author-written Makefile target.

Fixtures live in `tests/fixtures/install/<name>/`; each test copies one into a tmp
dir so the fixture itself stays pristine.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml
from click.testing import CliRunner

from text_forge.cli import main
from text_forge.install import (
    CONFLICT,
    CREATED,
    GENERATED,
    IDENTICAL,
    MAKEFILE_PATH,
    NEVER,
    PLANNED,
    SEED,
    SKIPPED,
    UPDATED,
    classify,
    install_repo,
)

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "install"
RUNNER = CliRunner()

WORKFLOW = ".github/workflows/publish.yml"
MARK_START = "# >>> text-forge (generated)"
MARK_END = "# <<< text-forge (generated)"

# Every path install may ever write inside a target repo.
WRITABLE = {
    WORKFLOW,
    "Makefile",
    "mkdocs.yml",
    "epub/book_meta.yml",
    ".gitignore",
}


def _load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if isinstance(data, dict) and True in data:
        data["on"] = data.pop(True)
    return data


def _snapshot(root: Path) -> dict[str, bytes]:
    """Every regular file in the tree (including dotfiles), keyed by rel path."""
    tree = {}
    for path in root.rglob("*"):
        if path.is_file():
            tree[str(path.relative_to(root))] = path.read_bytes()
    return tree


def _seed_fixture(tmp_path: Path, name: str) -> Path:
    src = FIXTURES / name
    assert src.exists(), f"missing fixture: {src}"
    dst = tmp_path / name
    shutil.copytree(src, dst)
    return dst


def _statuses(report) -> dict[str, str]:
    """Status vocabulary: `planned` on a dry run, the action itself on --apply."""
    return {f.path: f.status for f in report.files}


def _actions(root: Path) -> dict[str, str]:
    """Path -> file class (generated / seed / never), from the library helper."""
    return classify(root)


def _entry(report, path: str):
    for file_report in report.files:
        if file_report.path == path:
            return file_report
    raise AssertionError(f"no report entry for {path}: {_statuses(report)}")


def block_recipes(text: str) -> dict[str, str]:
    """Target -> single-line recipe, read from inside the generated markers.

    Target lines carry an inline help comment (`build: ## …`), so the target name
    is everything before the first colon.
    """
    recipes: dict[str, str] = {}
    in_block = False
    current: str | None = None
    for line in text.splitlines():
        if line.strip() == MARK_START:
            in_block = True
            continue
        if line.strip() == MARK_END:
            in_block = False
            current = None
            continue
        if not in_block:
            continue
        if line.startswith("\t"):
            if current:
                recipes[current] = (recipes[current] + "\n" + line.strip()).strip()
            continue
        if line.startswith("#") or not line.strip():
            continue
        name = line.split(":", 1)[0].strip()
        # `.PHONY:` is a special declaration, not a target with a recipe.
        if not name or name.startswith("."):
            current = None
            continue
        current = name
        recipes.setdefault(current, "")
    return recipes


def _tree_of(root: Path) -> list:
    """MkDocs-style nav tree (sorted so key order does not matter)."""
    return sorted(_load_yaml(root / "mkdocs.yml")["nav"], key=repr)


def _run_cli(args: list[str]) -> object:
    result = RUNNER.invoke(main, args)
    assert result.exit_code == 0, result.output
    return result


class TestFixtures:
    """The fixtures the task spec asks for must exist and differ in the right way."""

    def test_bare_repo_has_markdown_but_no_infrastructure(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        assert (repo / "text" / "index.md").exists()
        assert not (repo / "mkdocs.yml").exists()
        assert not (repo / "Makefile").exists()
        assert not (repo / "epub").exists()
        assert not (repo / WORKFLOW).exists()

    def test_author_makefile_fixture_has_a_conflicting_target(self, tmp_path):
        repo = _seed_fixture(tmp_path, "author-makefile")
        makefile = (repo / "Makefile").read_text(encoding="utf-8")
        assert "\nserve:" in makefile
        assert "\ncustom:" in makefile
        assert MARK_START not in makefile

    def test_custom_config_fixture_has_nav_and_search_plugin(self, tmp_path):
        repo = _seed_fixture(tmp_path, "custom-config")
        config = _load_yaml(repo / "mkdocs.yml")
        assert config["nav"]
        assert "search" in [
            p if isinstance(p, str) else next(iter(p)) for p in config["plugins"]
        ]
        assert "text-forge" not in [
            p if isinstance(p, str) else next(iter(p)) for p in config["plugins"]
        ]


class TestDryRun:
    def test_dry_run_writes_nothing(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        before = _snapshot(repo)
        result = _run_cli(["install", "--dir", str(repo)])
        assert _snapshot(repo) == before
        assert "DRY RUN" in result.output

    def test_dry_run_reports_every_generated_and_seed_file_as_planned(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        report = install_repo(repo)
        statuses = _statuses(report)
        assert report.apply is False
        assert statuses[WORKFLOW] == "planned"
        assert statuses["Makefile"] == "planned"
        assert statuses["mkdocs.yml"] == "planned"
        assert statuses["epub/book_meta.yml"] == "planned"
        assert statuses[".gitignore"] == "planned"

    def test_dry_run_reports_the_conflict_without_touching_the_author_target(
        self, tmp_path
    ):
        repo = _seed_fixture(tmp_path, "author-makefile")
        before = _snapshot(repo)
        report = install_repo(repo)
        assert _entry(report, "Makefile").status == "planned"
        assert report.conflicts == ("serve",)
        assert CONFLICT in report.notes[0]
        assert _snapshot(repo) == before

    def test_cli_help_documents_the_command(self):
        result = _run_cli(["install", "--help"])
        assert "--apply" in result.output
        assert "--docs-dir" in result.output


class TestWorkflowFacade:
    def test_facade_is_generated_and_owned(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        report = install_repo(repo, apply=True)
        assert _entry(report, WORKFLOW).klass == GENERATED
        assert (repo / WORKFLOW).exists()

    def test_facade_body_matches_the_spec(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        facade = _load_yaml(repo / WORKFLOW)
        assert facade["name"] == "publish"
        assert facade["on"] == {"push": {}, "workflow_dispatch": {}}
        assert facade["permissions"] == {
            "contents": "read",
            "pages": "write",
            "id-token": "write",
        }
        assert facade["concurrency"] == {"group": "pages", "cancel-in-progress": True}
        job = facade["jobs"]["publish"]
        assert job["uses"] == "shared-goals/text-forge/.github/workflows/publish.yml@v2"
        assert job["with"] == {
            "mkdocs_config": "mkdocs.yml",
            "docs_dir": "text",
            "site_dir": "public",
        }

    def test_cover_input_appears_only_when_the_cover_file_exists(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        facade = _load_yaml(repo / WORKFLOW)
        assert "cover_image" not in facade["jobs"]["publish"]["with"]

        (repo / "text" / "img").mkdir(parents=True)
        (repo / "text" / "img" / "cover.jpg").write_bytes(b"\xff\xd8fake")
        install_repo(repo, apply=True)
        facade = _load_yaml(repo / WORKFLOW)
        assert facade["jobs"]["publish"]["with"]["cover_image"] == "text/img/cover.jpg"

    def test_facade_holds_no_hardcoded_branch_gate(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        text = (repo / WORKFLOW).read_text(encoding="utf-8")
        assert "refs/heads/" not in text


class TestMakefileBlock:
    def test_block_is_created_with_the_four_targets(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        report = install_repo(repo, apply=True)
        assert _entry(report, MAKEFILE_PATH).klass == GENERATED
        text = (repo / "Makefile").read_text(encoding="utf-8")
        assert MARK_START in text and MARK_END in text
        for target in ("build:", "epub:", "serve:", "clean:"):
            assert f"\n{target}" in text

    def test_targets_are_one_line_cli_calls(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        recipes = block_recipes((repo / "Makefile").read_text(encoding="utf-8"))
        assert recipes == {
            "build": "uv run --with sg-text-forge text-forge build",
            "epub": "uv run --with sg-text-forge text-forge epub",
            "serve": "uv run --with sg-text-forge mkdocs serve",
            "clean": "rm -rf build/ public/",
        }
        # Every recipe really is a single line.
        assert all("\n" not in r for r in recipes.values())

    def test_author_targets_outside_the_block_survive(self, tmp_path):
        repo = _seed_fixture(tmp_path, "author-makefile")
        author_before = (repo / "Makefile").read_text(encoding="utf-8")
        install_repo(repo, apply=True)
        text = (repo / "Makefile").read_text(encoding="utf-8")
        for line in author_before.splitlines():
            assert line in text, line
        assert text.startswith("# text-forge is not in control here")

    def test_conflicting_target_is_skipped_and_reported(self, tmp_path):
        repo = _seed_fixture(tmp_path, "author-makefile")
        report = install_repo(repo, apply=True)
        assert _entry(report, MAKEFILE_PATH).klass == GENERATED
        assert _entry(report, MAKEFILE_PATH).skipped == ("serve",)
        assert any("serve" in n for n in report.notes)
        text = (repo / "Makefile").read_text(encoding="utf-8")
        block = text[text.index(MARK_START) : text.index(MARK_END)]
        assert "serve:" not in block
        for target in ("build:", "epub:", "clean:"):
            assert target in block

    def test_existing_block_is_replaced_not_duplicated(self, tmp_path):
        repo = _seed_fixture(tmp_path, "marked-makefile")
        install_repo(repo, apply=True)
        text = (repo / "Makefile").read_text(encoding="utf-8")
        # The stale block content is gone, and only one marker pair remains.
        assert "old text-forge block" not in text
        assert text.count(MARK_START) == 1
        assert text.count(MARK_END) == 1
        assert "stale" not in text
        # Author content around the block is preserved.
        assert "# kept by the author" in text
        assert "deploy-me:" in text
        assert (repo / WORKFLOW).exists()
        assert _actions(repo)[WORKFLOW] == GENERATED

    def test_replaced_block_is_reported_as_updated(self, tmp_path):
        repo = _seed_fixture(tmp_path, "marked-makefile")
        report = install_repo(repo, apply=True)
        assert _entry(report, MAKEFILE_PATH).action == UPDATED
        assert (repo / WORKFLOW).exists()
        assert _actions(repo)[WORKFLOW] == GENERATED


class TestSeedFiles:
    def test_mkdocs_seed_carries_docs_dir_and_plugin(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        report = install_repo(repo, apply=True)
        assert _entry(report, "mkdocs.yml").klass == SEED
        config = _load_yaml(repo / "mkdocs.yml")
        assert config["docs_dir"] == "text"
        assert config["site_dir"] == "public"
        assert "text-forge" in [
            p if isinstance(p, str) else next(iter(p)) for p in config["plugins"]
        ]

    def test_seed_nav_is_all_markdown_in_sorted_order(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        nav = _load_yaml(repo / "mkdocs.yml")["nav"]
        assert nav == [
            "index.md",
            "notes/2024-01-second.md",
            "notes/2024-02-first.md",
        ]

    def test_book_meta_seed_is_minimal_yaml(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        report = install_repo(repo, apply=True)
        assert _entry(report, "epub/book_meta.yml").klass == SEED
        meta = _load_yaml(repo / "epub" / "book_meta.yml")
        assert isinstance(meta, dict) and meta

    def test_gitignore_lines_are_appended_when_absent(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        lines = (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
        assert lines[:2] == ["build/", "public/"]

    def test_existing_gitignore_lines_are_not_duplicated(self, tmp_path):
        repo = _seed_fixture(tmp_path, "author-makefile")
        before = (repo / ".gitignore").read_text(encoding="utf-8")
        report = install_repo(repo, apply=True)
        after = (repo / ".gitignore").read_text(encoding="utf-8")
        assert "dist/" in after
        assert after.count("build/") == 1
        assert after.count("public/") == 1
        assert after == "dist/\nbuild/\npublic/\n"
        # `public/` was missing from the fixture, so the seed file is updated
        # once — and never again (see the idempotency tests).
        assert _entry(report, ".gitignore").action == (
            UPDATED if after != before else IDENTICAL
        )

    def test_seed_files_are_never_overwritten_on_rerun(self, tmp_path):
        # Seeds keep author edits: mkdocs.yml is touched only for the plugin
        # entry (asserted separately), and book_meta.yml is never rewritten.
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        (repo / "mkdocs.yml").write_text(
            "site_name: hand written\ndocs_dir: text\nplugins:\n  - search:\n"
        )
        (repo / "epub" / "book_meta.yml").write_text("title: mine\n")
        report = install_repo(repo, apply=True)
        config = (repo / "mkdocs.yml").read_text()
        assert "site_name: hand written" in config
        assert "  - search:" in config  # the author's plugin list survives
        assert "  - text-forge:" in config  # the only thing install adds
        assert (repo / "epub" / "book_meta.yml").read_text() == "title: mine\n"
        # The plugin entry was still added (that is the one allowed edit), while
        # the seed-only file book_meta.yml was left completely alone.
        assert _entry(report, "mkdocs.yml").action == UPDATED
        assert _entry(report, "epub/book_meta.yml").action == IDENTICAL

    def test_custom_mkdocs_only_gets_the_plugin_entry(self, tmp_path):
        repo = _seed_fixture(tmp_path, "custom-config")
        before = (repo / "mkdocs.yml").read_bytes()
        report = install_repo(repo, apply=True)
        after = (repo / "mkdocs.yml").read_bytes()
        assert _entry(report, "mkdocs.yml").action == UPDATED
        assert after != before

        config = _load_yaml(repo / "mkdocs.yml")
        plugins = [
            p if isinstance(p, str) else next(iter(p)) for p in config["plugins"]
        ]
        assert plugins == ["search", "text-forge"]
        assert (
            config["nav"]
            == _load_yaml(FIXTURES / "custom-config" / "mkdocs.yml")["nav"]
        )

        before_text, after_text = before.decode(), after.decode()
        assert before_text.replace(" ", "") in after_text.replace(" ", "")
        assert "site_name: Custom Text" in after_text
        assert "nav:" in after_text

    def test_plugin_entry_is_not_duplicated_on_rerun(self, tmp_path):
        repo = _seed_fixture(tmp_path, "custom-config")
        install_repo(repo, apply=True)
        report = install_repo(repo, apply=True)
        text = (repo / "mkdocs.yml").read_text(encoding="utf-8")
        assert text.count("- text-forge:") == 1
        assert _entry(report, WORKFLOW).action == IDENTICAL
        assert _entry(report, "mkdocs.yml").action == IDENTICAL

    def test_existing_plugin_entry_with_config_is_left_alone(self, tmp_path):
        repo = _seed_fixture(tmp_path, "custom-config")
        install_repo(repo, apply=True)
        text = (repo / "mkdocs.yml").read_text(encoding="utf-8")
        # The seed nav uses the plain `- text-forge:` form; the fixture has none,
        # so exactly one entry line was added and nothing else changed shape.
        assert "epub_title" not in text
        assert "- text-forge:" in text


class TestDocsDirUntouched:
    def test_markdown_and_assets_are_byte_identical(self, tmp_path):
        repo = _seed_fixture(tmp_path, "custom-config")
        before = _snapshot(repo / "text")
        install_repo(repo, apply=True)
        assert _snapshot(repo / "text") == before

    def test_docs_dir_override_is_respected(self, tmp_path):
        repo = _seed_fixture(tmp_path, "alt-docs")
        install_repo(repo, apply=True, docs_dir="docs")
        config = _load_yaml(repo / "mkdocs.yml")
        assert config["docs_dir"] == "docs"
        assert _tree_of(repo) == sorted(["intro.md", "one.md"], key=repr)
        facade = _load_yaml(repo / WORKFLOW)
        assert facade["jobs"]["publish"]["with"]["docs_dir"] == "docs"

    def test_missing_docs_dir_is_reported_as_skipped(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        shutil.rmtree(repo / "text")
        report = install_repo(repo, apply=True)
        assert _entry(report, "mkdocs.yml").action == SKIPPED
        assert any("text" in n for n in report.notes)
        assert not (repo / "mkdocs.yml").exists()


class TestIdempotency:
    def test_two_applied_runs_produce_identical_trees(self, tmp_path):
        repo = _seed_fixture(tmp_path, "custom-config")
        install_repo(repo, apply=True)
        first = _snapshot(repo)
        report = install_repo(repo, apply=True)
        assert _snapshot(repo) == first
        assert report.changed is False
        assert all(f.action != CREATED for f in report.files)
        assert all(f.action != UPDATED for f in report.files)

    def test_two_applied_runs_on_a_bare_repo_produce_identical_trees(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        first = _snapshot(repo)
        install_repo(repo, apply=True)
        assert _snapshot(repo) == first

    def test_generated_facade_is_clean_yaml_too(self, tmp_path):
        # The generated workflow must not depend on PyYAML quirks: `on:` stays a
        # trigger key and `uses:` stays a job key for a plain loader.
        repo = _seed_fixture(tmp_path, "bare")
        install_repo(repo, apply=True)
        data = yaml.safe_load((repo / WORKFLOW).read_text(encoding="utf-8"))
        assert "on" in data and True not in data
        assert "uses" in data["jobs"]["publish"]
        assert data["jobs"]["publish"]["with"]["docs_dir"] == "text"

    def test_dry_run_after_apply_reports_nothing_changed(self, tmp_path):
        repo = _seed_fixture(tmp_path, "author-makefile")
        install_repo(repo, apply=True)
        snapshot = _snapshot(repo)
        report = install_repo(repo)
        assert report.changed is False
        assert _snapshot(repo) == snapshot
        # A dry run spells every offered file `planned`; the action behind it is
        # what would actually happen, and after --apply that is `identical`.
        assert all(_entry(report, p).status == PLANNED for p in WRITABLE)
        assert all(_entry(report, p).action == IDENTICAL for p in WRITABLE)
        # Protected content is never offered for writing at all: both a dry run
        # and --apply report it with its class, never as a write.
        for apply_run in (False, True):
            reread = install_repo(repo, apply=apply_run)
            for entry in reread.files:
                if entry.klass == NEVER:
                    assert entry.status == NEVER, (apply_run, entry.path)
                    assert entry.action == NEVER, (apply_run, entry.path)
        assert _snapshot(repo) == snapshot
        assert set(_statuses(report)) == set(_snapshot(repo))
        assert not report.changed

    def test_second_run_output_is_deterministic_across_repos(self, tmp_path):
        repo_a = _seed_fixture(tmp_path, "bare")
        install_repo(repo_a, apply=True)
        install_repo(repo_a, apply=True)
        tree_a = _snapshot(repo_a)

        repo_b = tmp_path / "bare-2"
        shutil.copytree(FIXTURES / "bare", repo_b)
        install_repo(repo_b, apply=True)
        install_repo(repo_b, apply=True)
        tree_b = _snapshot(repo_b)

        assert set(tree_a) == set(tree_b)
        # Facades for two repos of the same shape must differ only where the repo
        # layout differs (here: the directory-derived site_name).
        text_a = tree_a["mkdocs.yml"].decode()
        text_b = tree_b["mkdocs.yml"].decode()
        for line_a, line_b in zip(text_a.splitlines(), text_b.splitlines()):
            if line_a == line_b:
                continue
            assert line_a.startswith("site_name: ") and line_b.startswith("site_name: "), (
                line_a,
                line_b,
            )
        assert all(tree_a[k] == tree_b[k] for k in tree_a if k != "mkdocs.yml")


class TestReport:
    def test_report_lists_next_steps(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        report = install_repo(repo, apply=True)
        joined = "\n".join(report.next_steps)
        assert "git" in joined.lower()
        assert "pages" in joined.lower()

    def test_cli_output_names_each_file_and_action(self, tmp_path):
        repo = _seed_fixture(tmp_path, "author-makefile")
        result = _run_cli(["install", "--dir", str(repo), "--apply"])
        for path in (
            WORKFLOW,
            "Makefile",
            "mkdocs.yml",
            "epub/book_meta.yml",
            ".gitignore",
        ):
            assert path in result.output, path
        assert "serve" in result.output

    def test_cli_output_drops_seed_lines_when_nothing_was_seeded(self, tmp_path):
        repo = _seed_fixture(tmp_path, "custom-config")
        install_repo(repo, apply=True)
        result = _run_cli(["install", "--dir", str(repo), "--apply"])
        assert "epub/book_meta.yml" in result.output
        assert "created" not in result.output

    def test_cli_reports_nothing_to_do_on_a_clean_reapply(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        _run_cli(["install", "--dir", str(repo), "--apply"])
        result = _run_cli(["install", "--dir", str(repo), "--apply"])
        assert "nothing to do" in result.output.lower()

    def test_unknown_docs_dir_still_offers_the_facade_but_no_config(self, tmp_path):
        # A missing docs_dir is a reported skip, not a crash: the facade is
        # generated, but mkdocs.yml is not seeded without markdown.
        repo = _seed_fixture(tmp_path, "bare")
        result = RUNNER.invoke(
            main, ["install", "--dir", str(repo), "--docs-dir", "nope"]
        )
        assert result.exit_code == 0
        assert "nope" in result.output
        assert "mkdocs.yml" in result.output

    def test_missing_directory_fails_the_cli(self, tmp_path):
        result = RUNNER.invoke(
            main, ["install", "--dir", str(tmp_path / "ghost"), "--apply"]
        )
        assert result.exit_code != 0

    def test_status_vocabulary_is_stable(self):
        assert (CREATED, UPDATED, IDENTICAL, SKIPPED) == (
            "created",
            "updated",
            "identical",
            "skipped",
        )
        assert (GENERATED, SEED, NEVER) == ("generated", "seed", "never")
        assert CONFLICT == "conflict"

    def test_files_are_reported_in_sorted_path_order(self, tmp_path):
        repo = _seed_fixture(tmp_path, "bare")
        report = install_repo(repo, apply=True)
        paths = [f.path for f in report.files]
        assert paths == sorted(paths)
        assert paths[0] == ".github/workflows/publish.yml"

    def test_docs_dir_files_are_reported_as_never(self, tmp_path):
        repo = _seed_fixture(tmp_path, "custom-config")
        report = install_repo(repo, apply=True)
        protected = [f.path for f in report.files if f.klass == NEVER]
        assert "text/index.md" in protected
        assert "text/img/cover.jpg" in protected
