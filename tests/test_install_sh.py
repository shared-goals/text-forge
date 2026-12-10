"""Tests for `scripts/install.sh` — the HTTPS bootstrap door.

The script is POSIX sh, so pytest can't import it; these tests pin the
contract mechanically: valid syntax, the exact install source (PyPI, not a
git ref), the preview-first default (no --apply baked in), and the no-sudo
promise. A live execution is a deployment concern, not a unit concern.
"""

import pathlib
import subprocess

SCRIPT = (
    pathlib.Path(__file__).resolve().parents[1] / "scripts" / "install.sh"
)


def _text() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def test_script_is_executable_and_posix_clean():
    import stat

    mode = SCRIPT.stat().st_mode
    assert mode & stat.S_IXUSR, "install.sh must be executable (chmod +x)"
    proc = subprocess.run(
        ["sh", "-n", str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr


def test_installs_the_pypi_package_not_a_git_ref():
    text = _text()
    assert "uv tool install --upgrade sg-text-forge" in text
    # The PyPI name only — no git+ ref that would live on main.
    assert "git+" not in text


def test_dry_run_by_default_args_pass_through():
    text = _text()
    # The exec line previews and passes args through; --apply is the
    # author's explicit second step, never baked into the door.
    assert 'text-forge install "$@"' in text
    assert 'text-forge install --apply' not in text


def test_no_sudo_and_uv_is_user_level():
    import re

    text = _text()
    assert "https://astral.sh/uv/install.sh" in text  # official user-level installer
    # "no sudo" is the documented promise; the pin is on actual invocations.
    assert re.search(r"^\s*sudo\b", text, re.MULTILINE) is None
    assert "| sudo" not in text


def test_pandoc_is_a_warning_not_an_install():
    text = _text()
    assert "pandoc" in _text()
    # EPUB-only dependency: warned about, never installed by a pipe.
    assert "apt-get" not in text and "brew install" not in text
