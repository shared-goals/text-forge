"""The editor UI's translation keys, pinned against the shipped overrides.

`mkdocs/overrides/assets/js/translations.json` is the single home of the
editor's UI strings; the HTML/JS under `mkdocs/overrides/` consumes it via
`data-i18n*` attributes and `t('key')` calls. This test replaces the old
`.github/skills/check-i18n` Makefile target (deleted together with the
Copilot-harness skill dir): a key the UI uses must exist, and a key nobody
uses is debt that misleads the next reader. The auto-fix and multi-language
machinery of the old script is deliberately not ported — nothing here ever
used it.
"""

from __future__ import annotations

import json
import pathlib
import re

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
TRANSLATIONS = (
    REPO_ROOT / "mkdocs" / "overrides" / "assets" / "js" / "translations.json"
)
OVERRIDES = REPO_ROOT / "mkdocs" / "overrides"

#: Only keys of this shape count as editor translations inside `t()` calls;
#: the overrides JS also calls `t()` with foreign keys that are none of our
#: business. `data-i18n*` attributes are not filtered — they are ours by
#: construction.
KEY_PATTERN = r"editor_\w+"


def _defined_keys() -> dict[str, str]:
    data = json.loads(TRANSLATIONS.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "translations.json root must be an object"
    assert all(not isinstance(v, dict) for v in data.values()), (
        "translations.json must stay a flat single-language object; "
        "multi-language structures are not supported here"
    )
    return data


def _used_keys() -> dict[str, str]:
    """Every translation key the overrides consume, as key -> first 'path:line'."""
    used: dict[str, str] = {}

    def keep(key: str, where: str) -> None:
        used.setdefault(key, where)

    for path in sorted(OVERRIDES.rglob("*.html")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for key in re.findall(r'data-i18n(?:-\w+)?="([^"]+)"', line):
                keep(key, f"{path.relative_to(REPO_ROOT)}:{n}")

    for path in sorted(OVERRIDES.rglob("*.js")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for key in re.findall(rf"t\(['\"]({KEY_PATTERN})['\"]\)", line):
                keep(key, f"{path.relative_to(REPO_ROOT)}:{n}")

    return used


class TestEditorTranslations:
    def test_every_key_the_ui_uses_is_defined(self):
        defined = set(_defined_keys())
        missing = {
            key: where for key, where in _used_keys().items() if key not in defined
        }
        assert not missing, (
            "translation keys used by the editor UI but missing from "
            f"{TRANSLATIONS.relative_to(REPO_ROOT)}: "
            + ", ".join(f"{key} ({where})" for key, where in sorted(missing.items()))
        )

    def test_no_unused_keys(self):
        unused = sorted(set(_defined_keys()) - set(_used_keys()))
        assert not unused, (
            "unused translation keys — remove them from translations.json "
            f"or wire them up: {unused}"
        )

    def test_the_scan_saw_the_editor_assets(self):
        # A vacuous scan (files moved, dir renamed) would pass both checks
        # above; pin that the sources of `used` really exist.
        assert _used_keys(), (
            "no data-i18n attributes or t() calls found under "
            f"{OVERRIDES.relative_to(REPO_ROOT)} — the scan sees nothing"
        )
