#!/usr/bin/env python3
"""grammar-run — one entry for the whole grammar check (text-forge).

The check is four steps: build the proofreading input (grammar-diff.py), glue it
behind the `grammar` prompt (job.py), run the job through a runner (pi-run.py),
then verify the report the model wrote (check-report-addresses.py).  Wiring those
steps together used to live in a content repo's Makefile, which made it
untestable shell and forced every behavior change to be a fork-rebase event.
It lives here instead: a content repo's `make grammar` stays one thin call, and
the logic moves with `git pull`.

Usage
    grammar-run.py --root PATH [--scope wtd|all] [--runner pi|stub]
                   [--since REF | --only FILE]

The ref-vs-file decision ("is the extra argument a commit or a path?") stays in
the Makefile — that is make argument parsing, not library logic — and arrives
here as an explicit `--since` / `--only`.

Exit codes
    0  checked, or nothing to check (empty diff), or stub runner
    1  a step failed: bad ref, root commit with no parent, diff/job/run failure,
       or report addresses that do not resolve

The footer appended to the job is model-facing prompt CONTENT and stays Russian,
exactly as the prompt itself is written in Russian.

Stdlib only; importing this module has no side effects.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from text_forge import console

GRAMMAR_DIFF_SCRIPT = REPO / "scripts" / "grammar-diff.py"
JOB_SCRIPT = REPO / "scripts" / "job.py"
PI_RUN_SCRIPT = REPO / "scripts" / "pi-run.py"
REPORT_CHECK_SCRIPT = REPO / "scripts" / "check-report-addresses.py"

INPUT_MD = "grammar-input.md"
INPUT_JSON = "grammar-input.json"
JOB_MD = "grammar-job.md"
REPORT_MD = "grammar-report.md"
BUILD_DIR = "build"


def _build_path(root: Path, name: str) -> str:
    """`build/<name>` resolved against `root`.

    grammar-diff/job.py resolve a relative artifact path against --root, so the
    paths handed to them must be root-anchored: the caller's cwd is not.
    """
    return str(root / BUILD_DIR / name)


#: What the model is told to do with the input, appended after it (job.py --footer).
#: Content, not plumbing: Russian by design, keep it verbatim.
GRAMMAR_FOOTER = (
    "Проверь добавленные строки выше и запиши отчёт в build/grammar-report.md "
    "(создай каталог, если нужно). Каждая находка — с адресом `файл:строка` из "
    "входа. В ответ напиши 3–5 строк свободным текстом без markdown-разметки: "
    "что проверено, сколько находок, где отчёт. Терминал не рендерит разметку."
)

RUNNERS = ("pi", "stub")
# grammar-diff's own codes, named for what they mean to the caller so the mapping
# reads as prose: artifacts written, or nothing added to check.
DIFF_OK = 0
NOTHING = 2

EXIT_OK = 0
EXIT_FAILED = 1

SubprocessRunner = Callable[..., subprocess.CompletedProcess]


class GrammarRunError(Exception):
    """A step of the pipeline failed; the message is what the user sees."""


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="grammar-run.py",
        description=(
            "Run the grammar pipeline: diff input -> grammar job -> runner -> "
            "report address check."
        ),
    )
    parser.add_argument(
        "--root", default=".", help="content repository root (default: cwd)"
    )
    parser.add_argument(
        "--scope",
        choices=("wtd", "all"),
        default="wtd",
        help="grammar-diff scope (default: wtd)",
    )
    parser.add_argument(
        "--runner",
        choices=RUNNERS,
        default="pi",
        help="pi: run the job through pi; stub: build the job, no model call",
    )
    parser.add_argument(
        "--since",
        default=None,
        metavar="REF",
        help="diff base, inclusive of that commit's own changes",
    )
    parser.add_argument(
        "--only",
        default=None,
        metavar="FILE",
        help="proofread this one file whole (no diff); excludes --since",
    )
    return parser.parse_args(argv)


def _uv_python(script: Path) -> list[str]:
    """Command prefix that runs `script` with text-forge's own environment."""
    return ["uv", "run", "--project", str(REPO), "python", str(script)]


def script_of(cmd: list[str]) -> str:
    """The script a composed command runs (used by tests and by the echo)."""
    if "python" in cmd:
        return cmd[cmd.index("python") + 1]
    return cmd[-1]


def _env_without_virtualenv() -> dict[str, str]:
    """A copy of os.environ minus VIRTUAL_ENV.

    The child resolves its own interpreter through `uv --project`; leaving a
    caller's VIRTUAL_ENV in place would make uv defer to that environment and run
    the content repo's deps instead of text-forge's.
    """
    env = os.environ.copy()
    env.pop("VIRTUAL_ENV", None)
    return env


def _run(
    cmd: list[str],
    runner: SubprocessRunner | None,
    *,
    env: dict[str, str] | None = None,
) -> int:
    do = runner or subprocess.run
    kwargs: dict = {"env": env if env is not None else _env_without_virtualenv()}
    result = do(cmd, **kwargs)
    return int(result.returncode)


def resolve_commit(root: Path, ref: str) -> str | None:
    """Full commit hash for `ref`, or None when it does not resolve."""
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "rev-parse",
            "--verify",
            "--quiet",
            f"{ref}^{{commit}}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def has_parent(root: Path, commit: str) -> bool:
    """False for the repository's root commit (nothing to diff against)."""
    proc = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{commit}^"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0 and bool(proc.stdout.strip())


def diff_args(args: argparse.Namespace) -> list[str]:
    """The scope flags grammar-diff receives (empty = working tree vs HEAD)."""
    if args.since:
        # --since wins: an unrestrictable range and a whole file are the same ask,
        # and grammar-diff reads the range as "everything".
        return ["--since", args.since]
    if args.only:
        return ["--only", args.only]
    return []


def run_grammar_diff(
    root: Path,
    args: argparse.Namespace,
    *,
    runner: SubprocessRunner | None = None,
    env: dict[str, str] | None = None,
) -> int:
    """Build the proofreading input; returns DIFF_OK or DIFF_NOTHING.

    Raises GrammarRunError on any other exit code (a bad ref, a git failure).
    """
    # The artifacts' directory is created by the caller (main), not here: a fake
    # root used by a test must stay side-effect-free, and the real root is created
    # once, at the top of main(), where a failure to create it is one clear error
    # instead of one per step.
    cmd = [
        *_uv_python(GRAMMAR_DIFF_SCRIPT),
        "--root",
        str(root),
        *diff_args(args),
        "--scope",
        args.scope,
        "--typo",
        "--md",
        _build_path(root, INPUT_MD),
        "--json",
        _build_path(root, INPUT_JSON),
    ]
    code = _run(cmd, runner, env=env)
    if code == DIFF_OK:
        return DIFF_OK
    if code == NOTHING:
        return NOTHING
    raise GrammarRunError(f"grammar-diff failed (exit {code})")


def run_job_build(
    footer: str,
    root: Path,
    out: str = JOB_MD,
    *,
    runner: SubprocessRunner | None = None,
    env: dict[str, str] | None = None,
    **_ignored,
) -> int:
    """Glue the prompt + input + footer into a runnable job file."""
    cmd = [
        *_uv_python(JOB_SCRIPT),
        "--prompt",
        "grammar",
        "--input",
        _build_path(root, INPUT_MD),
        "--footer",
        footer,
        "--out",
        _build_path(root, Path(out).name if out else JOB_MD),
    ]
    code = _run(cmd, runner, env=env)
    if code != 0:
        raise GrammarRunError(f"job build failed (exit {code})")
    return 0


def run_job_with_runner(
    runner_name: str,
    job: str,
    *,
    root: Path,
    runner: SubprocessRunner | None = None,
    env: dict[str, str] | None = None,
) -> int:
    """Hand the job to the configured runner; `stub` calls no model."""
    if runner_name == "stub":
        print(f"stub: model not called (job {job})")
        return 0
    cmd = [*_uv_python(PI_RUN_SCRIPT), job]
    code = _run(cmd, runner, env=env)
    if code != 0:
        raise GrammarRunError(f"runner failed (exit {code})")
    return 0


def run_report_check(
    root: Path,
    *,
    runner: SubprocessRunner | None = None,
    env: dict[str, str] | None = None,
) -> int:
    """Verify the report's `file:line` addresses against the files it cites."""
    report = _build_path(root, REPORT_MD)
    cmd = [*_uv_python(REPORT_CHECK_SCRIPT), report, str(root)]
    print(f"  check   {report}")  # what is being verified, before verifying it
    code = _run(cmd, runner, env=env)
    if code != 0:
        raise GrammarRunError(
            "report addresses do not resolve — fix the report (or the text) and rerun"
        )
    return 0


def _report_is_new(path: Path, before: int | None) -> bool:
    """Did this run produce the report?

    `before` is the report's mtime before the model ran, or None when there was no
    report. A report that did not exist and does now counts as new even when it
    shares the previous clock tick -- mtime granularity is coarse, and "same
    second" is not evidence that the model stayed silent.
    """
    if not path.is_file():
        return False
    if before is None:
        return True
    return path.stat().st_mtime_ns >= before


def main(
    argv: Sequence[str] | None = None, *, runner: SubprocessRunner | None = None
) -> int:
    """`runner` is the seam tests use: a stand-in for subprocess.run for every step."""
    args = parse_args(argv)
    root = Path(args.root).expanduser().resolve()

    if args.only and args.since:
        # Both given means "the whole file, because there is nothing to diff
        # against": a commit range is a restriction, and before the first commit
        # there is nothing to restrict. grammar-diff takes --since alone, so the
        # file drops out and the reason is printed for the caller to read.
        print(
            f"==> grammar: whole file {args.only}, since {args.since} — nothing "
            "before it to diff against, so the file is read whole "
            "(use --only <file> --since HEAD)"
        )
    elif args.only:
        print(f"==> grammar: whole file {args.only}")
    elif args.since:
        base = resolve_commit(root, args.since)
        if base is None:
            console.fail(f"not a ref or commit: {args.since}")
            return EXIT_FAILED
        # "--since REF" is inclusive of REF's own changes, and grammar-diff takes an
        # exclusive base, so the base handed on is REF's parent. A ref naming the
        # root commit has no parent to name; the ref itself is passed through and
        # grammar-diff's own "no parent: X" answer is the message the user gets --
        # one place to fix it, in the tool that reports it.
        if has_parent(root, base):
            args.since = f"{base}^"
        print(f"==> grammar: since {args.since}, inclusive")
    else:
        print("==> grammar: working tree vs HEAD")

    try:
        (root / BUILD_DIR).mkdir(parents=True, exist_ok=True)
        if run_grammar_diff(root, args, runner=runner) == NOTHING:
            print("nothing to check — no job built")
            return EXIT_OK
        run_job_build(GRAMMAR_FOOTER, root, runner=runner)
        # A report already on disk did not come from this run, so its state is
        # recorded now: if the same file is there afterwards, the model wrote nothing
        # and re-checking an old report would blame this text for the last one.
        report = root / BUILD_DIR / REPORT_MD
        report_before = report.stat().st_mtime_ns if report.is_file() else None
        runner_code = run_job_with_runner(
            args.runner, _build_path(root, JOB_MD), root=root, runner=runner
        )
    except GrammarRunError as exc:
        console.fail(str(exc))
        return EXIT_FAILED

    if runner_code != 0:
        console.fail(f"runner {args.runner} reported failure (exit {runner_code})")
        return EXIT_FAILED

    if args.runner == "pi" and _report_is_new(report, report_before):
        print(f"report: {BUILD_DIR}/{REPORT_MD} (written by this run)")
        try:
            run_report_check(root, runner=runner)
        except GrammarRunError as exc:
            console.fail(str(exc))
            return EXIT_FAILED
    else:
        print(
            f"report check skipped (runner {args.runner}, report {BUILD_DIR}/{REPORT_MD})"
        )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
