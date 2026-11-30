"""EPUB appendix for cited books (`scripts/mkdocs-combine.py`, mkdocs mode).

Chapters cite books with `[Название](books/<slug>.md#quote_N)`, but the book
pages are not in the nav, so those links were dead weight in the EPUB. The
combiner now scans the nav chapters for citations, appends a
`# Приложение: цитируемая литература` section holding the cited notes, and
rewrites every book link to an anchor inside that appendix (or to the live site
URL when the book is not cited, i.e. a p3-references entry).

The script is loaded by path (like `tests/test_wtd_inventory.py`), so unit tests
can call `mode_mkdocs` directly and read the citation set it recorded.
"""

import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys
import zipfile

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "mkdocs-combine.py"
# spec-loading does not add the script's directory to sys.path (unlike
# `python mkdocs-combine.py`), so the sibling import (mkdocs_common) needs it.
sys.path.insert(0, str(SCRIPT_PATH.parent))

_spec = importlib.util.spec_from_file_location("mkdocs_combine", SCRIPT_PATH)
assert _spec is not None
mkdocs_combine = importlib.util.module_from_spec(_spec)
# register before exec_module: annotations resolved from sys.modules need it
sys.modules[_spec.name] = mkdocs_combine
assert _spec.loader is not None
_spec.loader.exec_module(mkdocs_combine)

SITE_URL = "https://text.sharedgoals.ru/"
BOOK_HEADER = re.compile(r"^(#{1,6})\s+(.*?)\s*(?:\{#([^}]+)\})?\s*$", re.MULTILINE)


def script_source() -> str:
    """The combine script's own text — the file under test, not a copy."""
    return SCRIPT_PATH.read_text(encoding="utf-8")


def combine(config_path, **kwargs):
    """Run mkdocs mode and return (text, cited-slugs, captured stderr).

    `last_cited_slugs` is the side channel the combiner reports its citation set
    through — the contract that lets a test check "p3 links do not extend it".
    """
    import io
    from contextlib import redirect_stderr

    err = io.StringIO()
    with redirect_stderr(err):
        text = mkdocs_combine.mode_mkdocs(str(config_path), **kwargs)
    cited = getattr(mkdocs_combine, "last_cited_slugs", None)
    assert cited is not None, (
        "mode_mkdocs must record the citation set in `last_cited_slugs`"
    )
    return text, cited, err.getvalue()


# --------------------------------------------------------------------------- #
# Content                                                                     #
# --------------------------------------------------------------------------- #

MKDOCS_YML = """site_name: Appendix Fixture
site_url: https://text.sharedgoals.ru/

docs_dir: docs
site_dir: site

nav:
  - 'Вводная':
    - index.md
  - 'Главы':
    - p1-chapter.md
  - References: p3-references.md
"""

INDEX_MD = """---
title: Home
created: 2024-01-15
---

# Текст

Глава ссылается на [Родную речь](books/vayl-rodnaya-rech.md#review), на [Дубас](books/dubas-momenty-schastya.md#quote_1) и на главу
[Дальше](p1-chapter.md#chapter).

/// chapter-dates
Создано: 2024-01-15
///
"""

CHAPTER_MD = """---
title: Глава
created: 2024-02-01
---

# Глава про цитаты {#chapter}

## Цитаты в главе {#chapter-quotes}

Текст с [цитатой](books/dubas-momenty-schastya.md#quote_2) и книгой без
якоря [Родная речь](books/vayl-rodnaya-rech.md).

Книга, которой нет на диске: [Нет-книга](books/otvertaya-kniga.md#quote_1).
"""

P3_MD = """---
title: Книги как фундамент
---

# Книги как фундамент

- Много счастья: [Моменты счастья](books/dubas-momenty-schastya.md)
- Список прочитанного: [Азазель](books/akunin-azazel.md#review)
- Тоже из списка: [Мастер и Маргарита](books/bulgakov-master-i-margarita.md)
"""

DUBAS_MD = """---
title: "Много счастья без занудства"
author: Алексей Дубас
tags:
  - book
status: unread
livelib_book: "https://www.livelib.ru/book/1003047920"
livelib_review: "https://www.livelib.ru/review/3575245"
my_mark: 7
---

## Много счастья без занудства {#review}

Странно, что рецензия только одна

/// details | Сноска рукой автора
Тело старой сноски — контент, не свойства заметки.
///

## Цитаты

### 1 ^quote_1

> Одна история про счастье.
>
> Конец первой цитаты.

— [LiveLib](https://www.livelib.ru/quote/47123888)

### Цитата 2 ^quote_2

> Вторая история про счастье.

— [LiveLib](https://www.livelib.ru/quote/47123889)
"""

VAYL_MD = """---
title: "Родная речь. Уроки изящной словесности"
author: Петр Вайль, Александр Генис
tags:
  - book
status: read
livelib_book: "https://www.livelib.ru/work/1000880978-rodnaya-rech"
---

## Цитаты

### 1 ^quote_1

> Радищев родил декабристов.

— [LiveLib](https://www.livelib.ru/quote/180475)
"""

AKUNIN_MD = """---
title: "Азазель"
author: Борис Акунин
status: read
livelib_book: "https://www.livelib.ru/book/1003629901"
---
"""


def write_project(
    root: pathlib.Path, books: dict[str, str] | None = None
) -> pathlib.Path:
    """Write the tiny content project; `books` overrides `text/books/<slug>.md`."""
    root = pathlib.Path(root)
    docs = root / "docs"
    (docs / "books").mkdir(parents=True, exist_ok=True)
    (root / "mkdocs.yml").write_text(MKDOCS_YML, encoding="utf-8")
    (docs / "index.md").write_text(INDEX_MD, encoding="utf-8")
    (docs / "p1-chapter.md").write_text(CHAPTER_MD, encoding="utf-8")
    (docs / "p3-references.md").write_text(P3_MD, encoding="utf-8")
    notes = {"dubas-momenty-schastya": DUBAS_MD, "vayl-rodnaya-rech": VAYL_MD}
    notes.update(books or {})
    for slug, text in notes.items():
        (docs / "books" / f"{slug}.md").write_text(text, encoding="utf-8")
    return root / "mkdocs.yml"


def frontmatter(text: str) -> str:
    """The note's own frontmatter block, fences included."""
    assert text.startswith("---\n")
    return text[: text.index("\n---", 3) + 4]


def book_section(text: str, slug: str) -> str:
    """The appendix section for `slug`, up to the next `## ` heading."""
    start = text.index(f"{{#{slug}}}")
    line_start = text.rindex("\n", 0, start) + 1
    rest = text[line_start:]
    tail = re.search(r"^## (?!#)", rest[3:], re.MULTILINE)
    return rest if tail is None else rest[: tail.start() + 3]


# --------------------------------------------------------------------------- #
# 1. citation scan                                                            #
# --------------------------------------------------------------------------- #


class TestCitationScan:
    def test_cited_set_comes_from_the_nav_chapters(self, tmp_path):
        config = write_project(tmp_path)
        _, cited, _ = combine(config)
        assert cited == {
            "dubas-momenty-schastya",
            "vayl-rodnaya-rech",
            # cited, but the note is not on disk — still part of the scan
            "otvertaya-kniga",
        }

    def test_links_in_p3_references_do_not_extend_the_citation_set(self, tmp_path):
        config = write_project(tmp_path)
        _, cited, _ = combine(config)
        # p3 repeats one cited slug and adds two books of its own
        assert "akunin-azazel" not in cited
        assert "bulgakov-master-i-margarita" not in cited
        # the one slug p3 repeats is there because a chapter cites it, not p3
        assert "dubas-momenty-schastya" in cited

    def test_appendix_holds_one_section_per_cited_book_that_exists(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert "# Приложение: цитируемая литература" in text
        assert "{#dubas-momenty-schastya}" in text
        assert "{#vayl-rodnaya-rech}" in text
        # a book with no note is not in the appendix, and its links stay put
        assert "{#otvertaya-kniga}" not in text
        # ... and neither is a p3-only book
        assert "{#akunin-azazel}" not in text

    def test_sections_are_ordered_by_slug(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        dubas = text.index("{#dubas-momenty-schastya}")
        vayl = text.index("{#vayl-rodnaya-rech}")
        assert dubas < vayl  # alphabetical: d before v
        # nav order (index, chapter, p3) is untouched
        assert text.index("# Текст") < text.index("# Глава про цитаты")
        assert text.index("# Книги как фундамент") < dubas

    def test_missing_book_is_skipped_with_a_warning(self, tmp_path):
        config = write_project(tmp_path)
        text, _, err = combine(config)
        assert "otvertaya-kniga" in err
        assert "[WARN]" in err
        # the missing book leaves no half-written section behind, and its path
        # link is gone: the live site page carries that anchor
        assert "otvertaya" not in text.split("# Приложение: цитируемая")[1]
        assert (
            "[Нет-книга](https://text.sharedgoals.ru/books/otvertaya-kniga/"
            "#quote_1)" in text
        )


# --------------------------------------------------------------------------- #
# 2. appendix generation                                                      #
# --------------------------------------------------------------------------- #


class TestAppendixSection:
    def test_frontmatter_is_stripped(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        section = book_section(text, "dubas-momenty-schastya")
        assert "livelib_book" not in section
        assert "tags:" not in section
        # the note's own body survived
        assert "Странно, что рецензия только одна" in section

    def test_attribution_lands_after_the_heading_and_before_the_review(
        self, tmp_path
    ):
        """The appendix carries the author and the clickable source, from the
        same function the site uses — the note's frontmatter is the only source
        of both, so a rebuilt note (body starts at the review) still attributes.
        """
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        section = book_section(text, "dubas-momenty-schastya")
        lines = [l for l in section.split("\n") if l.strip()]
        assert lines[0] == "## Много счастья без занудства {#dubas-momenty-schastya}"
        assert lines[1] == "Автор: Алексей Дубас"
        assert lines[2] == (
            "Ссылка: [https://www.livelib.ru/book/1003047920]"
            "(https://www.livelib.ru/book/1003047920)"
        )
        # the review is what follows the attribution
        assert lines[3].startswith("### ")
        # the body carries no duplicate of either line
        assert section.count("Автор: Алексей Дубас") == 1
        assert section.count("Ссылка: [https://www.livelib.ru/book/1003047920]") == 1

    def test_a_stored_work_url_is_not_rewritten_into_a_book_url(self, tmp_path):
        """A note naming a work sends the reader to that work: /work/ and /book/
        are different LiveLib objects, so the stored path segment is kept."""
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        section = book_section(text, "vayl-rodnaya-rech")
        url = "https://www.livelib.ru/work/1000880978-rodnaya-rech"
        assert f"Ссылка: [{url}]({url})" in section
        assert "/book/" not in section

    def test_no_shelf_and_no_rating_in_the_appendix(self, tmp_path):
        """The EPUB reader gets attribution, not the site's shelf/rating lines.

        The fixture note declares a real `status:` and `my_mark:` — the site
        renders those for its own reader — and the combined document the EPUB is
        built from must not carry them.
        """
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert "status: unread" in frontmatter(DUBAS_MD)  # the fact is declared
        assert "my_mark: 7" in frontmatter(DUBAS_MD)
        assert "Полка:" not in text
        assert "Оценка:" not in text

    def test_legacy_body_property_lines_are_left_as_body_text(self, tmp_path):
        """A note not yet regenerated still reads: its old property paragraphs
        are body text, and nothing here silently deduplicates them.

        The lines are kept where they are (after the attribution, before the
        review), so the reader sees the old note until the corpus is rebuilt.
        """
        legacy = DUBAS_MD.replace(
            "## Много счастья без занудства {#review}",
            "Полка: Непрочитённые\n\n## Много счастья без занудства {#review}",
        )
        config = write_project(tmp_path, books={"dubas-momenty-schastya": legacy})
        text, _, _ = combine(config)
        section = book_section(text, "dubas-momenty-schastya")
        lines = [l for l in section.split("\n") if l.strip()]
        # generated attribution first, then the note's own leftover line
        assert lines[1] == "Автор: Алексей Дубас"
        assert lines[3] == "Полка: Непрочитённые"

    def test_note_without_attribution_data_gets_no_lines(self, tmp_path):
        """A note carrying neither author nor source starts at its review."""
        bare = VAYL_MD.replace(
            'author: Петр Вайль, Александр Генис\n', "").replace(
            'livelib_book: "https://www.livelib.ru/work/1000880978-rodnaya-rech"\n', ""
        )
        config = write_project(tmp_path, books={"vayl-rodnaya-rech": bare})
        text, _, _ = combine(config)
        section = book_section(text, "vayl-rodnaya-rech")
        assert "Автор:" not in section
        assert "Ссылка:" not in section
        # the section is still a real section, with its quotes
        assert "### Цитаты" in section
        assert "#### 1 {#vayl-rodnaya-rech-quote_1}" in section

    def test_the_script_imports_the_package_the_way_its_siblings_do(self):
        """The appendix shares its attribution with the site, so the script has
        to reach `text_forge` from BOTH places it runs: the checkout
        (`python scripts/mkdocs-combine.py`) and the installed shared-data copy
        (`sys.prefix/share/text-forge/scripts/`, which has no package beside it).

        Same convention as `scripts/wtd-inventory.py`: a `REPO` derived from the
        script's own path, put on `sys.path`, then a plain package import. No
        `sys.modules` surgery and no filesystem probing beyond that.
        """
        src = script_source()
        assert re.search(
            r"^REPO = Path\(__file__\)\.resolve\(\)\.parents\[1\]$", src, re.MULTILINE
        )
        assert "if str(REPO) not in sys.path:" in src
        assert re.search(
            r"^from text_forge\.book_attribution import render_book_attribution$",
            src,
            re.MULTILINE,
        )
        # and the top-level imports keep MkDocs out of the EPUB path: the
        # script feeds pandoc, it does not render a site
        top_imports = [
            l for l in src.split("\n") if l.startswith(("import ", "from "))
        ]
        assert not any("mkdocs." in l for l in top_imports)

    def test_the_installed_copy_is_the_same_script(self):
        """The script the CLI runs lives under `sys.prefix/share`; it must carry
        the same attribution call, or the EPUB silently keeps the old output
        while `scripts/` reads right. Refresh with
        `uv sync --offline --reinstall-package sg-text-forge`."""
        installed = (
            pathlib.Path(sys.prefix)
            / "share"
            / "text-forge"
            / "scripts"
            / "mkdocs-combine.py"
        )
        if not installed.exists():
            pytest.skip("text-forge shared-data scripts are not installed here")
        assert installed.read_text(encoding="utf-8") == script_source()

    def test_heading_is_the_frontmatter_title_carrying_the_slug_id(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert "## Много счастья без занудства {#dubas-momenty-schastya}" in text
        assert "## Родная речь. Уроки изящной словесности {#vayl-rodnaya-rech}" in text

    def test_note_headings_shift_one_level(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        # `## Цитаты` arrived as `###`, the quote heading as `####`
        vayl = book_section(text, "vayl-rodnaya-rech")
        assert [len(m.group(1)) for m in BOOK_HEADER.finditer(vayl)] == [2, 3, 4]

    def test_quote_text_and_attribution_are_kept(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        vayl = book_section(text, "vayl-rodnaya-rech")
        assert "> Радищев родил декабристов." in vayl
        # livelib is an external site: the attribution link stays as it is
        assert "— [LiveLib](https://www.livelib.ru/quote/180475)" in vayl

    def test_blockquote_carried_id_is_not_a_link_target(self, tmp_path):
        """The pre-0.7.4 shape — the id at the end of a blockquote line — is not
        supported: no heading can carry it, and a silent `<a id>` span would leave
        an anchor the corpus does not actually have. So the stale note gets no
        section at all, its chapter link falls back to the live site page, and the
        build stops — see `TestStaleCorpusGuard`."""
        stale = DUBAS_MD.replace(
            # one id moves onto the blockquote line (old shape), the other stays
            # on its heading (supported shape): the note is mixed
            "### 1 ^quote_1\n\n> Одна история про счастье.\n>\n> Конец первой цитаты.",
            "> Одна история про счастье.\n>\n> Конец первой цитаты. ^quote_1",
        )
        config = write_project(tmp_path, books={"dubas-momenty-schastya": stale})
        with pytest.raises(ValueError) as excinfo:
            combine(config)
        # no `#<slug>-quote_N` was fabricated for it: the guard reports it instead
        assert "dubas-momenty-schastya-quote_" not in str(excinfo.value)
        assert "dubas-momenty-schastya.md" in str(excinfo.value)

    def test_heading_id_is_the_only_anchor_shape(self, tmp_path):
        """`### N ^quote_N` -> `#### N {#<slug>-quote_N}`; the id leaves the
        heading text but survives as the heading attribute. The heading TEXT is
        free — `### 1` and `### Цитата 2` land on the same kind of anchor."""
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        vayl = book_section(text, "vayl-rodnaya-rech")
        assert "#### 1 {#vayl-rodnaya-rech-quote_1}" in vayl
        assert "^quote_" not in vayl
        dubas = book_section(text, "dubas-momenty-schastya")
        assert "#### 1 {#dubas-momenty-schastya-quote_1}" in dubas
        # a worded heading keeps its text and still carries the namespaced id
        assert "#### Цитата 2 {#dubas-momenty-schastya-quote_2}" in dubas

    def test_quote_heading_numbering_is_not_invented(self, tmp_path):
        """A quote that carries no id gets no header — nothing is invented for it."""
        unnumbered = DUBAS_MD.replace("### 1 ^quote_1\n\n", "")
        config = write_project(tmp_path, books={"dubas-momenty-schastya": unnumbered})
        text, _, _ = combine(config)
        section = book_section(text, "dubas-momenty-schastya")
        # the quote that lost its heading got no `#### N` in its place
        assert "#### 1 " not in section
        # the other one, which kept its heading, still has its anchor
        assert "#### Цитата 2 {#dubas-momenty-schastya-quote_2}" in section

    def test_review_id_is_dropped(self, tmp_path):
        """`{#review}` would collide between books; the book's own `<slug>` is
        the review target, so the review heading keeps only its title."""
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert "{#review}" not in text
        assert "### Много счастья без занудства\n" in text


# --------------------------------------------------------------------------- #
# 3. link rewriting                                                           #
# --------------------------------------------------------------------------- #


class TestLinkRewriting:
    def test_cited_book_link_points_at_the_book_section(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert "[Родную речь](#vayl-rodnaya-rech)" in text

    def test_review_anchor_is_rewritten_to_the_book_section(self, tmp_path):
        """`#review` is documented as the review target, and the book section
        carries that anchor — so a `#review` link lands on the book."""
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert "[Родную речь](#vayl-rodnaya-rech)" in text
        assert "(books/vayl-rodnaya-rech.md#review)" not in text
        # no LOCAL `#review` anchor survives: it would collide across books. Only
        # the live-site URL of an uncited book may still carry one
        assert "](#review)" not in text
        assert "(#review" not in text

    def test_quote_anchor_is_rewritten_to_the_namespaced_id(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert "[Родную речь](#dubas-momenty-schastya#quote_1)" not in text
        assert "(dubas-momenty-schastya.md" not in text
        assert "(#dubas-momenty-schastya-quote_1)" in text
        assert "[цитатой](#dubas-momenty-schastya-quote_2)" in text

    def test_uncited_book_links_go_to_the_live_site(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert (
            "[Азазель](https://text.sharedgoals.ru/books/akunin-azazel/#review)" in text
        )
        assert (
            "[Мастер и Маргарита](https://text.sharedgoals.ru/books/"
            "bulgakov-master-i-margarita/)" in text
        )

    def test_uncited_book_url_is_built_from_the_config_site_url(self, tmp_path):
        config = write_project(tmp_path)
        override = "https://example.com/books-site/"
        text, _, _ = combine(config, site_url=override)
        assert f"[Азазель]({override}books/akunin-azazel/#review)" in text

    def test_site_url_default_is_the_shared_goals_site(self, tmp_path):
        import inspect

        params = inspect.signature(mkdocs_combine.mode_mkdocs).parameters
        assert "site_url" in params
        assert params["site_url"].default == SITE_URL

    def test_chapter_link_to_a_missing_book_goes_to_the_live_site(self, tmp_path):
        """A cited book whose note is absent has no appendix section, so its
        `#quote_N` can only be answered by the live page that really has it."""
        config = write_project(tmp_path)
        text, cited, _ = combine(config)
        assert "otvertaya-kniga" in cited  # cited, but skipped from the appendix
        assert "(books/otvertaya-kniga.md" not in text
        assert (
            "[Нет-книга](https://text.sharedgoals.ru/books/otvertaya-kniga/"
            "#quote_1)" in text
        )

    def test_chapter_links_still_rewrite_to_their_anchors(self, tmp_path):
        """The old behaviour of the combiner survives the appendix work."""
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        assert "[Дальше](#chapter)" in text


# --------------------------------------------------------------------------- #
# 4. id collision guard                                                       #
# --------------------------------------------------------------------------- #


class TestIdCollisionGuard:
    def test_duplicate_note_id_fails_loudly(self, tmp_path):
        """A note whose own heading already carries the slug id would give two
        sections the same anchor — that must raise, not rename silently."""
        stolen = DUBAS_MD.replace(
            "## Много счастья без занудства {#review}",
            "## Много счастья без занудства {#vayl-rodnaya-rech}",
        )
        config = write_project(tmp_path, books={"vayl-rodnaya-rech": stolen})
        with pytest.raises(ValueError, match="vayl-rodnaya-rech"):
            combine(config)

    def test_duplicate_quote_id_fails_loudly(self, tmp_path):
        """One note declaring the same quote id on two headings would emit it
        twice."""
        stolen = VAYL_MD.replace(
            "### 1 ^quote_1",
            "### 1 ^quote_1\n\n### 1 again ^quote_1\n\n> Ещё цитата.\n",
        )
        config = write_project(tmp_path, books={"vayl-rodnaya-rech": stolen})
        with pytest.raises(ValueError, match="vayl-rodnaya-rech-quote_1"):
            combine(config)

    def test_a_chapter_anchor_colliding_with_a_slug_fails_loudly(self, tmp_path):
        """The guard looks at the WHOLE document, not only the appendix."""
        chapter = CHAPTER_MD.replace("{#chapter}", "{#vayl-rodnaya-rech}")
        config = write_project(tmp_path)
        (config.parent / "docs" / "p1-chapter.md").write_text(chapter, encoding="utf-8")
        with pytest.raises(ValueError, match="vayl-rodnaya-rech"):
            combine(config)

    def test_the_plain_project_has_no_collision(self, tmp_path):
        config = write_project(tmp_path)
        text, _, _ = combine(config)
        # ids arrive as heading attributes only — the `<a id="…">` span shape is gone
        ids = re.findall(r"\{#([^}]+)\}", text)
        assert ids, "the appendix should declare anchors"
        assert not re.findall(r'<a id="[^"]+"></a>', text)
        assert len(ids) == len(set(ids))


# --------------------------------------------------------------------------- #
# 4b. stale-corpus guard: a `^quote_N` id no heading carries                  #
# --------------------------------------------------------------------------- #


class TestStaleCorpusGuard:
    """The one supported corpus shape is a quote id on a heading:
    `### N ^quote_N` (the heading TEXT is free — the id is the contract).

    The pre-0.7.4 shape — the id at the end of a blockquote line — cannot become
    a heading attribute, and emitting a substitute anchor would fabricate an
    anchor the corpus does not have. So the build STOPS instead, naming the file
    and the ids: a silent dangling `#<slug>-quote_N` is what this prevents.
    """

    STALE_BOOK_MD = """---
title: "Старая страница"
author: Кобо Абэ
---

## Цитаты

> Первая цитата.
>
> Конец первой. ^quote_1

— [LiveLib](https://www.livelib.ru/quote/1)

> Вторая цитата. ^quote_2

— [LiveLib](https://www.livelib.ru/quote/2)
"""

    def cite_stale_book(self, tmp_path) -> pathlib.Path:
        """Write the project, then make a chapter cite the stale note — the guard
        watches the books the text really cites, and an uncited note is nobody's
        anchor. `write_project` returns the config, so the chapter is rewritten
        against its own `docs/` directory."""
        config = write_project(tmp_path, books={"stale-book": self.STALE_BOOK_MD})
        chapter = (
            CHAPTER_MD + "\nСтарая страница: [Старая](books/stale-book.md#quote_1).\n"
        )
        (config.parent / "docs" / "p1-chapter.md").write_text(chapter, encoding="utf-8")
        return config

    def test_blockquote_carried_id_fails_the_combine(self, tmp_path):
        config = self.cite_stale_book(tmp_path)
        with pytest.raises(ValueError, match="quote_"):
            combine(config)

    def test_error_names_the_file_and_the_ids(self, tmp_path):
        config = self.cite_stale_book(tmp_path)
        with pytest.raises(ValueError) as excinfo:
            combine(config)
        message = str(excinfo.value)
        # the ids are reported by their block id, which is what a human greps for
        assert "quote_1" in message
        assert "quote_2" in message
        assert "stale-book.md" in message

    def test_error_reaches_the_cli_with_a_nonzero_exit(self, tmp_path):
        """The guard is a build error, not a warning: `text-forge epub` exits
        non-zero and the message is in the log."""
        if shutil.which("pandoc") is None:
            pytest.skip("pandoc not installed")
        project = self.cite_stale_book(tmp_path)
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "text_forge.cli",
                "epub",
                "--config",
                str(project),
                "--build-dir",
                str(tmp_path / "build"),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            cwd=str(REPO_ROOT),
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        )
        assert proc.returncode != 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        assert "stale-book.md" in proc.stdout + proc.stderr
        assert "quote_1" in proc.stdout + proc.stderr

    def test_heading_id_page_still_builds(self, tmp_path):
        """The guard fires on the stale shape only — a new-format note (id on the
        heading, any heading text) is unaffected."""
        config = write_project(tmp_path)
        text, cited, err = combine(config)
        assert "vayl-rodnaya-rech" in cited
        assert "#### 1 {#vayl-rodnaya-rech-quote_1}" in text
        # the scan of a clean corpus says nothing
        assert "[ERROR]" not in err

    def test_a_non_quote_block_id_on_a_prose_line_is_not_a_quote(self, tmp_path):
        """The guard watches `^quote_N` only: some other block id (`^note_1`) is
        nobody's quote anchor and must not stop a build."""
        prose = CHAPTER_MD + "\nПометка на строке. ^note_1\n"
        config = write_project(tmp_path)
        (config.parent / "docs" / "p1-chapter.md").write_text(prose, encoding="utf-8")
        text, _, _ = combine(config)
        assert "^note_1" in text


# --------------------------------------------------------------------------- #
# 5. end to end: combine -> pandoc -> EPUB                                    #
# --------------------------------------------------------------------------- #


def run_pandoc(*args, cwd=None):
    proc = subprocess.run(
        ["pandoc", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        cwd=str(cwd) if cwd else None,
    )
    if proc.returncode != 0:
        raise AssertionError(f"pandoc failed ({proc.returncode}):\n{proc.stderr}")
    return proc


def test_epub_contains_the_appendix_anchors(tmp_path):
    """combine -> pandoc (lua filter) -> epub3, then read the EPUB XHTML."""
    if shutil.which("pandoc") is None:
        pytest.skip("pandoc not installed")

    project = write_project(tmp_path)
    build = tmp_path / "build"
    build.mkdir()
    docs = tmp_path / "docs"

    combined = build / "text_combined.md"
    combined.write_text(mkdocs_combine.mode_mkdocs(str(project)), encoding="utf-8")

    normalized = build / "pandoc.md"
    run_pandoc(
        str(combined),
        "--from",
        "markdown",
        "--to",
        "markdown",
        "--lua-filter",
        str(REPO_ROOT / "scripts" / "pymdown-pandoc.lua"),
        "--output",
        str(normalized),
        cwd=tmp_path,
    )

    epub = build / "book.epub"
    run_pandoc(
        str(normalized),
        "--from",
        "markdown+smart",
        "--to",
        "epub3",
        "--standalone",
        "--toc",
        "--toc-depth=2",
        "--resource-path",
        str(docs),
        "--output",
        str(epub),
        cwd=tmp_path,
    )

    assert epub.exists() and epub.stat().st_size > 0
    with zipfile.ZipFile(epub) as zf:
        pages = [
            (pathlib.PurePosixPath(name).name, zf.read(name).decode("utf-8", "replace"))
            for name in sorted(zf.namelist())
            if name.endswith((".xhtml", ".html"))
        ]
    xhtml = "\n".join(body for _, body in pages)

    # the appendix landed in the book, with the anchors the chapters point at
    assert "Приложение: цитируемая литература" in xhtml
    assert 'id="dubas-momenty-schastya"' in xhtml
    assert 'id="vayl-rodnaya-rech"' in xhtml
    # the only quote anchor shape left is a HEADING id, and it survives the two
    # pandoc passes as the section id pandoc gives that heading
    assert 'id="vayl-rodnaya-rech-quote_1"' in xhtml
    assert 'id="dubas-momenty-schastya-quote_1"' in xhtml
    assert 'id="dubas-momenty-schastya-quote_2"' in xhtml
    # no `books/<slug>.md` path link survives anywhere in the XHTML
    assert "books/dubas-momenty-schastya.md" not in xhtml
    # external attribution survived
    assert "https://www.livelib.ru/quote/47123888" in xhtml
    # the appendix carries the book attribution: the name, and the source as a
    # real clickable link (frontmatter-only note — the body carries neither).
    # Pandoc collapses a link whose text IS its url into its autolink form
    # `<url>`, which is the same visible text and the same target, so either
    # spelling of the link counts and the check is against the raw url.
    assert "Автор: Алексей Дубас" in xhtml
    assert (
        "https://www.livelib.ru/book/1003047920"
        in xhtml  # the target the reader is sent to
    )
    assert (
        '<a href="https://www.livelib.ru/book/1003047920"'
        in xhtml  # ... and it really is a link, not bare text
    )
    assert "Автор: Петр Вайль, Александр Генис" in xhtml
    work = "https://www.livelib.ru/work/1000880978-rodnaya-rech"
    assert f'<a href="{work}"' in xhtml
    # a /work/ url stayed a /work/ url through both pandoc passes: no edition id
    # was invented for it
    assert "livelib.ru/book/1000880978" not in xhtml
    # and each attribution appears exactly once in the whole book — no duplicate
    # line from the appendix and the note body both emitting it
    assert xhtml.count("Автор: Алексей Дубас") == 1
    assert xhtml.count("Автор: Петр Вайль, Александр Генис") == 1
    # the site's shelf/rating lines stay out of the EPUB
    assert "Полка:" not in xhtml
    assert "Оценка:" not in xhtml
    # and every link into the book resolves to an id that exists in it. Pandoc
    # rewrites a cross-file `#slug` into `chNNN.xhtml#slug`, so anchors are
    # compared as (file, id) pairs. External links are not the book's business —
    # the live site is — so only relative targets are checked.
    own_pages = {name for name, _ in pages}
    ids: set[tuple[str, str]] = set()
    for name, body in pages:
        ids.update((name, anchor) for anchor in re.findall(r'\bid="([^"]+)"', body))
    targets: set[tuple[str, str]] = set()
    for name, body in pages:
        for anchor in re.findall(r'href="#([^"]+)"', body):
            targets.add((name, anchor))
        for target, anchor in re.findall(r'href="([^"#:]+)#([^"/]+)"', body):
            file_name = pathlib.PurePosixPath(target).name
            if file_name in own_pages:
                targets.add((file_name, anchor))
    broken = {
        f"{src}#{anchor}" for (src, anchor) in targets if (src, anchor) not in ids
    }
    assert not broken, f"dangling anchors in EPUB: {sorted(broken)}"
    # the chapters really link into the appendix, not just near it
    assert ("ch004.xhtml", "dubas-momenty-schastya-quote_1") in targets
    assert ("ch004.xhtml", "vayl-rodnaya-rech") in targets


def test_cli_combine_writes_the_appendix(tmp_path):
    """`text-forge epub` drives the same script through build.py — the appendix
    must reach `build/text_combined.md`.

    The installed copy under `sys.prefix/share/text-forge/scripts/` is a separate
    file from `scripts/` (uv copies the build artifacts), so it goes stale on every
    edit: refresh it with `uv sync --offline --reinstall-package sg-text-forge`
    before running this. The assertions below pin a quote heading anchor, which
    only the current code can produce.
    """
    if shutil.which("pandoc") is None:
        pytest.skip("pandoc not installed")

    project = write_project(tmp_path)
    build = tmp_path / "build"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "text_forge.cli",
            "epub",
            "--config",
            str(project),
            "--build-dir",
            str(build),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        cwd=str(REPO_ROOT),
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    combined = (build / "text_combined.md").read_text(encoding="utf-8")
    assert "# Приложение: цитируемая литература" in combined
    assert "## Много счастья без занудства {#dubas-momenty-schastya}" in combined
    assert "### 1 {#vayl-rodnaya-rech-quote_1}" in combined
    # the combined markdown the EPUB is built from carries the attribution,
    # from frontmatter only — author and clickable source, once each, and no
    # shelf/rating line
    assert "Автор: Алексей Дубас" in combined
    assert (
        "Ссылка: [https://www.livelib.ru/book/1003047920]"
        "(https://www.livelib.ru/book/1003047920)"
    ) in combined
    assert combined.count("Автор: Алексей Дубас") == 1
    assert "Полка:" not in combined
    assert "Оценка:" not in combined
