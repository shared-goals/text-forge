"""Tests for `scripts/grammar-run.py` — the grammar pipeline orchestrator.

Two things are worth pinning down, and both used to live in a content repo's
Makefile where they were untestable shell:

  1. argument assembly — which flags reach grammar-diff / job.py / pi-run, and
     the exact Russian footer string that goes into the job (model-facing
     CONTENT, so it stays Russian verbatim);
  2. the exit-code mapping — grammar-diff's 2 means "nothing to check", which is
     a success for the caller, while any other non-zero is a failure.

The subprocess layer is monkeypatched for the unit cases; the runner under test
is `stub`, so no model and no network is involved.  A tiny fixture repo (same
shape as `tests/test_grammar_cli.py`) backs the cases that really run.
"""

import importlib.util
import pathlib
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "grammar-run.py"
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def _load():
    spec = importlib.util.spec_from_file_location("grammar_run", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


grammar_run = _load()


def git(repo, *args):
    env = {
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return proc.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A content-shaped repo with one prose edit in scope."""
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "text").mkdir()
    (tmp_path / "text" / "index.md").write_text(
        "---\ntitle: Hub\n---\n\n# Что делать\n\nСтарая строка.\n", encoding="utf-8"
    )
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "text" / "index.md").write_text(
        "---\ntitle: Hub\n---\n\n# Что делать\n\nНовая мысль автора.\n",
        encoding="utf-8",
    )
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "edit")
    return tmp_path, base, git(tmp_path, "rev-parse", "HEAD")


class Recorder:
    """Stand-in for subprocess.run: records argv, replays canned exit codes.

    `results` maps a script name (the file `python` is asked to run) to a return
    code; the default return code is 0. `artifacts` maps a script name to
    (flag, fixture file): the step is then made to leave that content where the
    flag points, so the following step sees the state this step claims.
    """

    def __init__(self, results=None, default=0, artifacts=None):
        self.calls = []
        self.results = dict(results or {})
        self.default = default
        self.artifacts = dict(artifacts or {})

    def __call__(self, cmd, *args, **kwargs):
        # Called as run(cmd, env=...) by the code under test; kwargs are recorded so
        # a test can assert on the environment the child would have seen.
        self.calls.append(list(cmd))
        self.last_kwargs = kwargs
        script = pathlib.Path(grammar_run.script_of(cmd)).name
        if script in self.artifacts:
            flag, fixture = self.artifacts[script]
            # A step whose artifact has no flag of its own (--out for the job, no
            # flag at all for the model's report) is written next to a path the
            # command does carry: a report sits beside the job it came from, in the
            # same build/ directory.
            anchor = (
                pathlib.Path(cmd[cmd.index(flag) + 1])
                if flag in cmd
                else pathlib.Path(cmd[-1])
            )
            target = anchor.parent / fixture_target(fixture)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                (FIXTURES / fixture).read_text(encoding="utf-8"), encoding="utf-8"
            )
        return subprocess.CompletedProcess(cmd, self.results.get(script, self.default))


#: Which file a fixture becomes when a step is made to leave it behind: the real
#: artifact name, so the next step finds it where the pipeline says it will.
FIXTURE_TARGETS = {
    "grammar-job.txt": "grammar-job.md",
    "grammar-report-bad-address.txt": "grammar-report.md",
}


def fixture_target(fixture: str) -> str:
    if fixture in FIXTURE_TARGETS:
        return FIXTURE_TARGETS[fixture]
    return fixture


class TestArgAssembly:
    def test_working_tree_scope_passes_no_diff_flag(self):
        args = grammar_run.parse_args(["--root", "/w", "--scope", "wtd"])
        assert grammar_run.diff_args(args) == []

    def test_only_file_is_forwarded(self):
        args = grammar_run.parse_args(["--root", "/w", "--only", "text/p1.md"])
        assert grammar_run.diff_args(args) == ["--only", "text/p1.md"]

    def test_since_ref_is_forwarded(self):
        args = grammar_run.parse_args(["--root", "/w", "--since", "abc123"])
        assert grammar_run.diff_args(args) == ["--since", "abc123"]

    def test_scope_typo_and_artifacts_reach_the_diff(self):
        calls = Recorder()
        grammar_run.run_grammar_diff(
            pathlib.Path("/w"),
            grammar_run.parse_args(["--root", "/w", "--scope", "all"]),
            runner=calls,
        )
        cmd = calls.calls[0]
        assert cmd[:2] == ["uv", "run"]
        assert cmd[cmd.index("--project") + 1] == str(grammar_run.REPO)
        assert pathlib.Path(grammar_run.script_of(cmd)).name == "grammar-diff.py"
        assert cmd[cmd.index("--root") + 1] == "/w"
        assert cmd[cmd.index("--scope") + 1] == "all"
        assert "--typo" in cmd
        assert cmd[cmd.index("--md") + 1] == str(
            pathlib.Path("/w") / "build" / "grammar-input.md"
        )
        assert cmd[cmd.index("--json") + 1] == str(
            pathlib.Path("/w") / "build" / "grammar-input.json"
        )

    def test_internal_env_drops_virtual_env(self):
        assert "VIRTUAL_ENV" not in grammar_run._env_without_virtualenv()

    def test_job_cmd_carries_prompt_input_and_footer(self):
        calls = Recorder()
        grammar_run.run_job_build("FOOTER", pathlib.Path("/w"), runner=calls)
        cmd = calls.calls[0]
        build = pathlib.Path("/w") / "build"
        assert pathlib.Path(grammar_run.script_of(cmd)).name == "job.py"
        assert cmd[cmd.index("--prompt") + 1] == "grammar"
        assert cmd[cmd.index("--input") + 1] == str(build / "grammar-input.md")
        assert cmd[cmd.index("--footer") + 1] == "FOOTER"
        assert cmd[cmd.index("--out") + 1] == str(build / "grammar-job.md")

    def test_footer_is_the_russian_model_facing_text(self):
        """The footer is prompt CONTENT: Russian, and it must stay verbatim."""
        footer = grammar_run.GRAMMAR_FOOTER
        assert "Проверь добавленные строки выше" in footer
        assert "build/grammar-report.md" in footer
        assert "файл:строка" in footer
        assert "3–5 строк" in footer

    def test_pi_runner_gets_the_job_path(self):
        calls = Recorder()
        grammar_run.run_job_with_runner(
            "pi", "/w/build/grammar-job.md", root=pathlib.Path("/w"), runner=calls
        )
        cmd = calls.calls[0]
        assert cmd[:2] == ["uv", "run"]
        assert pathlib.Path(grammar_run.script_of(cmd)).name == "pi-run.py"
        assert cmd[-1] == "/w/build/grammar-job.md"

    def test_stub_runner_runs_nothing(self):
        calls = Recorder()
        assert (
            grammar_run.run_job_with_runner(
                "stub", "build/grammar-job.md", root=pathlib.Path("/w"), runner=calls
            )
            == 0
        )
        assert calls.calls == []

    def test_unknown_runner_is_rejected(self):
        with pytest.raises(SystemExit) as exc:
            grammar_run.parse_args(["--root", "/w", "--runner", "cursor"])
        assert exc.value.code == 2

    def test_since_with_only_keeps_the_range(self):
        # Both given reads as "the whole file, because there is nothing to diff
        # against", and grammar-diff takes the range alone.
        args = grammar_run.parse_args(
            ["--root", "/w", "--since", "x", "--only", "y.md"]
        )
        assert grammar_run.diff_args(args) == ["--since", "x"]


class TestExitCodeMapping:
    def test_nothing_to_check_maps_to_nothing(self):
        calls = Recorder(default=2)
        assert (
            grammar_run.run_grammar_diff(
                pathlib.Path("/w"),
                grammar_run.parse_args(["--root", "/w"]),
                runner=calls,
            )
            == grammar_run.NOTHING
        )

    def test_diff_failure_raises(self):
        calls = Recorder(default=1)
        with pytest.raises(grammar_run.GrammarRunError):
            grammar_run.run_grammar_diff(
                pathlib.Path("/w"),
                grammar_run.parse_args(["--root", "/w"]),
                runner=calls,
            )

    def test_main_exits_zero_when_there_is_nothing_to_check(self, tmp_path, capsys):
        # A content repo whose only commit is empty inside text/: the diff yields
        # no added lines, grammar-diff exits 2, the pipeline must stop happily.
        git(tmp_path, "init", "-q", "-b", "main")
        (tmp_path / "text").mkdir()
        (tmp_path / "text" / "index.md").write_text(
            "---\ntitle: Hub\n---\n\n", encoding="utf-8"
        )
        git(tmp_path, "add", "-A")
        git(tmp_path, "commit", "-q", "-m", "base")
        git(tmp_path, "commit", "--allow-empty", "-q", "-m", "nothing added")
        rc = grammar_run.main(
            ["--root", str(tmp_path), "--since", "HEAD~1", "--runner", "stub"]
        )
        assert rc == 0
        assert "nothing to check" in capsys.readouterr().out
        assert not (tmp_path / "build" / "grammar-job.md").exists()

    def test_main_builds_the_job_for_a_whole_file_with_stub_runner(self, repo, capsys):
        root, _base, _head = repo
        # The diff really runs (it writes build/grammar-input.md); the job build is
        # emulated from a fixture so the test does not depend on prompt rendering.
        rc = grammar_run.main(
            ["--root", str(root), "--only", "text/index.md", "--runner", "stub"],
            runner=Recorder(artifacts={"job.py": ("--out", "grammar-job.txt")}),
        )
        out = capsys.readouterr().out
        assert rc == 0
        assert "grammar-job.md" in out
        assert (root / "build" / "grammar-job.md").is_file()
        # A stub run calls no model, so the address check is skipped.
        assert "report check skipped" in out

    def test_main_fails_on_unresolvable_ref(self, repo, capsys):
        root, _base, _head = repo
        rc = grammar_run.main(["--root", str(root), "--since", "not-a-ref"])
        assert rc == 1
        assert "not a ref or commit: not-a-ref" in capsys.readouterr().err

    def test_main_reports_a_whole_file_when_the_answer_is_all_added(self, repo, capsys):
        """The answer to "what changed since the first commit" is: everything.

        A commit range is a restriction; with nothing before the first commit there
        is nothing to restrict, so --only --since HEAD is the honest scope. The
        caller reads that back from the line the run prints and sends the next one
        -- which is why the line has to carry both the shape and the reason.
        """
        root, _base, _head = repo
        rc = grammar_run.main(
            ["--root", str(root), "--only", "text/index.md", "--since", "HEAD"]
        )
        assert rc == 0
        out = capsys.readouterr().out
        assert "--only <file> --since HEAD" in out
        assert "nothing before it to diff against" in out

    def test_main_fails_when_report_addresses_do_not_resolve(self, repo, capsys):
        root, _base, _head = repo
        # A real model run: diff, job and pi-run all execute; pi-run writes the job's
        # answer, which is the model's report, and that report cites a line past the
        # end of the file. Only the report is faked -- by writing the bad report
        # after the pipeline has already read the report's state -- so the freshness
        # rule and the address check are both the real ones.
        real_run = subprocess.run
        report = root / "build" / "grammar-report.md"

        def run(cmd, *args, **kwargs):
            done = real_run(cmd, *args, **kwargs)
            if pathlib.Path(grammar_run.script_of(cmd)).name == "pi-run.py":
                report.parent.mkdir(parents=True, exist_ok=True)
                report.write_text(
                    (FIXTURES / "grammar-report-bad-address.txt").read_text(
                        encoding="utf-8"
                    ),
                    encoding="utf-8",
                )
            return done

        rc = grammar_run.main(
            ["--root", str(root), "--only", "text/index.md"], runner=run
        )
        out = capsys.readouterr()
        assert rc == 1
        assert "addresses do not resolve" in out.err
        # The check says which report it read: without this line a failure looks like
        # a crash of the checker rather than a verdict about a specific file.
        assert str(report) in out.out

    def test_report_check_is_skipped_when_no_report_exists(self, repo, capsys):
        root, _base, _head = repo
        seen = []

        def fake(cmd, *args, **kwargs):
            seen.append(pathlib.Path(grammar_run.script_of(cmd)).name)
            return subprocess.CompletedProcess(cmd, 0)

        rc = grammar_run.main(
            ["--root", str(root), "--only", "text/index.md"], runner=fake
        )
        assert rc == 0
        assert "check-report-addresses.py" not in seen
        assert "report check skipped" in capsys.readouterr().out
