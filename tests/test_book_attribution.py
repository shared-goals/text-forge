"""`text_forge/book_attribution.py` — the one attribution renderer.

Both renderers of a book note's frontmatter (the MkDocs plugin, the EPUB
appendix in `scripts/mkdocs-combine.py`) ask this module for the reader-facing
attribution paragraphs, so the wording, the URL rules and the omission rules
cannot drift apart between the site and the book.

The contract pinned here:

- `Автор: <author>` then `Ссылка: [<url>](<url>)`, in that order;
- a line is omitted when its field is missing or unusable, and each field
  decides on its own;
- the URL is the stored value VERBATIM — `/work/` stays `/work/`, a slug tail
  stays, the link text is the URL itself;
- nothing the frontmatter says can become HTML or a second link.

The function takes an ALREADY-PARSED mapping: it parses nothing, imports no
MkDocs, and knows no platform.
"""

import re

import pytest

from text_forge.book_attribution import render_book_attribution

BOOK_URL = "https://www.livelib.ru/book/1000443129"


def lines(meta):
    """The attribution as raw non-empty lines (a missing field pads nothing in)."""
    return [line for line in render_book_attribution(meta) if line]


# --------------------------------------------------------------------------- #
# the full block                                                             #
# --------------------------------------------------------------------------- #


class TestFullBlock:
    def test_author_then_link_in_that_order(self):
        assert lines({"author": "Анатолий Рыбаков", "livelib_book": BOOK_URL}) == [
            "Автор: Анатолий Рыбаков",
            f"Ссылка: [{BOOK_URL}]({BOOK_URL})",
        ]

    def test_author_is_plain_text_and_link_text_is_the_url_itself(self):
        out = lines({"author": "Петр Вайль, Александр Генис", "livelib_book": BOOK_URL})
        # nothing in the author line is markup: a reader sees exactly the name
        assert re.fullmatch(r"Автор: [^<>\[\]()]+", out[0])
        # and what the reader sees as the link text is what it clicks
        text = out[1][len("Ссылка: ") :]
        m = re.fullmatch(r"\[(https?://\S+)\]\((\S+)\)", text)
        assert m
        assert m.group(1) == m.group(2) == BOOK_URL

    def test_a_list_author_is_not_a_name(self):
        """The generator writes author as one scalar line, so a YAML list is
        nothing the renderer is asked to interpret: no line rather than a guess
        about joining (YAGNI — no shape that never reaches the page)."""
        assert lines({"author": ["Петр Вайль", "Александр Генис"]}) == []

    def test_author_value_is_the_stored_value_verbatim(self):
        """No name-order repair, no transliteration — rendering only."""
        assert lines({"author": "Чехов Антон"}) == ["Автор: Чехов Антон"]


# --------------------------------------------------------------------------- #
# the /work/ case: what is stored is what is shown                           #
# --------------------------------------------------------------------------- #


class TestStoredUrlIsUsedVerbatim:
    @pytest.mark.parametrize(
        "url",
        [
            "https://www.livelib.ru/book/1000443129",
            "http://www.livelib.ru/book/1000443129",
            "https://livelib.ru/book/1000443129",
            "https://www.livelib.ru/book/1000699994-zona-sergej-dovlatov",
            "https://www.livelib.ru/work/1007148466-skazhi-zhizni-da-viktor-frankl",
            "https://livelib.ru/work/1000880978",
        ],
    )
    def test_book_and_work_urls_are_kept_as_stored(self, url):
        assert lines({"livelib_book": url}) == [f"Ссылка: [{url}]({url})"]

    def test_a_work_url_is_not_reconstructed_into_a_book_url(self):
        """/work and /book are different objects on LiveLib — a work and one of
        its editions — so a note naming a work must send the reader to that
        work. Rewriting the path segment would point at an edition the corpus
        never declared."""
        work = "https://www.livelib.ru/work/1007148466-skazhi-zhizni-da-viktor-frankl"
        out = "\n".join(lines({"author": "Виктор Франкл", "livelib_book": work}))
        assert "/book/" not in out
        assert out == (
            "Автор: Виктор Франкл\n"
            f"Ссылка: [{work}]({work})"
        )

    def test_a_non_numeric_id_has_no_page_to_point_at(self):
        """An id-less value is no page, so no link line is padded in — and the
        author line, which is independent, still renders."""
        assert lines({"author": "Анатолий Рыбаков", "livelib_book": "no-id-here"}) == [
            "Автор: Анатолий Рыбаков"
        ]

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "   ",
            "livelib.ru/book/1000443129",       # no scheme: not a link
            "ftp://livelib.ru/book/1",          # not a web scheme
            "javascript:alert(1)",
            "javascript:///book/1",
            "javascript:alert(document.cookie)",
            "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
            "vbscript:msgbox(1)",
            "file:///etc/passwd",
            "https:///book/123",
            "https://evil.example/book/123",
            "https://livelib.ru.example.com/book/123",
            "https://livelib.ru/book/123?next=evil.example",
            "https://livelib.ru/book/123#quote_1",
            "https://www.livelib.ru/review/900-x",
            "https://www.livelib.ru/quote/101",
            "https://www.livelib.ru/author/1267409-shvetskij",
            1000443129,
            None,
            ["https://www.livelib.ru/book/1000443129"],
            {"url": "https://www.livelib.ru/book/1000443129"},
        ],
    )
    def test_nothing_unusable_becomes_a_link(self, url):
        assert lines({"author": "Анатолий Рыбаков", "livelib_book": url}) == [
            "Автор: Анатолий Рыбаков"
        ]


# --------------------------------------------------------------------------- #
# what may sit in the author field                                          #
# --------------------------------------------------------------------------- #


class TestAuthorValidity:
    @pytest.mark.parametrize(
        "author",
        [
            "Анатолий Рыбаков",
            "Митрополит Тихон",
            "Чан Ким, Рене Моборн",
            "Кобо Абэ",
            "А. Конан Дойл",
            "Чехов Антон",
            "А. Рыбаков",
            "Кинг С.",
            "А. И. Куприн",
        ],
    )
    def test_a_person_name_renders(self, author):
        assert lines({"author": author}) == [f"Автор: {author}"]

    @pytest.mark.parametrize(
        "author",
        [
            None,
            "",
            "   ",
            "4,6",                                  # a rating is not a name
            "10",
            "А. Ф.",                              # initials only
            ["Сергей", "4,6"],                    # a list with an unusable part
            {"name": "Сергей Довлатов"},
            4.6,
        ],
    )
    def test_a_non_name_renders_no_author_line(self, author):
        assert lines({"author": author, "livelib_book": BOOK_URL}) == [
            f"Ссылка: [{BOOK_URL}]({BOOK_URL})"
        ]

    @pytest.mark.parametrize(
        "author",
        [
            "<script>alert(1)</script>",
            "<img src=x onerror=alert(1)>",
            "Добро пожаловать <br/>",
            "Виктор [ссылка](https://evil.example) Франкл",
            "Автор: подделка](https://evil.example)",
            "`code` Франкл",
            # one balanced pair is the shape of a name: «Митрополит Тихон»,
            # «Владимир (старший)» — so it stays; anything unbalanced, or a
            # tag-looking name, is not
            "Рыбаков Анатолий",
            "@чужой-якорь",
        ],
    )
    def test_frontmatter_cannot_inject_markup_into_the_author_line(self, author):
        out = lines({"author": author})
        line = out[0] if out else ""
        for forbidden in ("<", ">", "[", "]", "(", ")", "`"):
            assert forbidden not in line, forbidden
        # whatever survives is still the note's own text, prefixed by the label
        if out:
            assert line.startswith("Автор: ")
            assert line[len("Автор: ") :].strip() == line[len("Автор: ") :]


# --------------------------------------------------------------------------- #
# omission, and the limits of the function                                   #
# --------------------------------------------------------------------------- #


class TestOmission:
    def test_nothing_usable_writes_nothing(self):
        assert lines({}) == []
        assert lines({"title": "Тяжёлый песок", "status": "read"}) == []
        assert lines({"author": "4,6", "livelib_book": "no-id-here"}) == []

    def test_fields_omit_independently(self):
        """Each line stands on its own data: one field being unusable must not
        drag the other down, and one being present must not pad the other in."""
        assert lines({"author": "Анатолий Рыбаков"}) == ["Автор: Анатолий Рыбаков"]
        assert lines({"livelib_book": BOOK_URL}) == [f"Ссылка: [{BOOK_URL}]({BOOK_URL})"]
        assert lines({"author": "", "livelib_book": BOOK_URL}) == [
            f"Ссылка: [{BOOK_URL}]({BOOK_URL})"
        ]
        assert lines({"author": "Анатолий Рыбаков", "livelib_book": ""}) == [
            "Автор: Анатолий Рыбаков"
        ]

    def test_shelf_and_rating_are_not_attribution(self):
        """`status` / `my_mark` belong to the site's own lines and to the p3
        shelves; attribution is the name and the source, nothing else."""
        assert lines({"status": "read", "my_mark": 10}) == []
        for forbidden in ("Полка", "Оценка"):
            assert forbidden not in "\n".join(
                lines({"author": "Х", "status": "read", "my_mark": 10})
            )

    def test_no_other_key_is_read_as_a_source(self):
        """Only the canonical book/work field names the source page: a review or
        quote url is a different object, and `livelib_editions` is a list of
        alternative editions, not the page the note is about."""
        assert lines({"livelib_review": "https://www.livelib.ru/review/900"}) == []
        assert lines({"livelib_quote": "https://www.livelib.ru/quote/101"}) == []
        assert lines({"book_url": "https://www.livelib.ru/book/1"}) == []
        assert lines({"url": "https://www.livelib.ru/book/1"}) == []
        assert lines({"livelib_editions": ["https://www.livelib.ru/book/1"]}) == []

    def test_no_mangling_of_surrounding_text(self):
        """The function returns paragraphs and nothing else: no heading, no
        anchor, no leading/trailing blank line, no frontmatter fence — and the
        caller's join (`\n\n`) reproduces the paragraphs exactly."""
        out = lines({"author": "Анатолий Рыбаков", "livelib_book": BOOK_URL})
        for line in out:
            assert line.strip() == line
            assert not line.startswith("#")
            assert not line.startswith("---")
            assert "{" not in line
            assert "^" not in line
        joined = "\n\n".join(out)
        assert joined.split("\n\n") == out
        assert not joined.startswith("\n")
        assert not joined.endswith("\n")

    def test_input_mapping_is_not_modified(self):
        meta = {"author": " Анатолий Рыбаков ", "livelib_book": f"  {BOOK_URL}  "}
        before = dict(meta)
        out = lines(meta)
        assert meta == before
        # and the values are trimmed for display
        assert out == ["Автор: Анатолий Рыбаков", f"Ссылка: [{BOOK_URL}]({BOOK_URL})"]

    def test_a_missing_field_is_not_the_same_as_an_empty_one(self):
        """Neither puts anything on the page."""
        assert lines({"title": "Тяжёлый песок"}) == []
        assert lines({"author": None, "livelib_book": None}) == []
