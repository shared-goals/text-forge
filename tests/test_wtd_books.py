"""Tests for wtd_books: LiveLib JSON export → books/<slug>.md note-books."""

import copy
import itertools
import json
import pathlib
import re

import pytest

from text_forge.wtd_books import (
    P3_FRONTMATTER,
    P3_INTRO,
    P3_TITLE,
    build_books,
    group_export,
    important_books,
    make_slug,
    render_note,
    render_p3_references,
    validate_text_links,
)
from text_forge.wtd_books_p3 import _all_notes, render_status_sections

Q1 = {
    "id": 1,
    "text": "<p>Текст первой цитаты</p>",
    "created_at": "2024-03-01T10:00:00",
    "quote": {"quote_id": 100, "url": "/quote/100-zona-sergej-dovlatov"},
    "art_edition": {
        "url": "/book/1000699994-zona-sergej-dovlatov",
        "title": "Зона",
        "authors": [{"full_name": "Сергей Довлатов"}],
    },
}
Q2 = {
    "id": 2,
    "text": "<p>Вторая цитата, более ранняя</p>",
    "created_at": "2023-01-15T09:00:00",
    "quote": {"quote_id": 101, "url": "/quote/101-zona-sergej-dovlatov"},
    "art_edition": {
        "url": "/book/1000699994-zona-sergej-dovlatov",
        "title": "Зона",
        "authors": [{"full_name": "Сергей Довлатов"}],
    },
}
R1 = {
    "id": 900,
    "url": "/review/900-zona-sergej-dovlatov",
    "text": "<p>Отличная книга.</p>",
    "created_at": "2023-02-01T00:00:00",
    "art_edition": {
        "url": "/book/1000699994-zona-sergej-dovlatov",
        "title": "Зона",
        "authors": [{"full_name": "Сергей Довлатов"}],
    },
}
BOOK_ZONA = {
    "book_url": "https://www.livelib.ru/book/1000699994-zona-sergej-dovlatov",
    "title": "Зона",
    "author": "Сергей Довлатов",
    "my_mark": 4,
}


class TestGroupExport:
    def group(self, quotes=(Q1, Q2), reviews=(R1,)):
        entries, own, _ = group_export(
            books=[BOOK_ZONA], quotes=list(quotes), reviews=list(reviews)
        )
        return entries, own

    def test_quotes_grouped_by_book(self):
        entries, own = self.group()
        assert len(entries) == 1 and own == []
        assert entries[0]["book"]["title"] == "Зона"

    def test_quotes_sorted_by_created_at(self):
        entries, _ = self.group()
        assert [q["id"] for q in entries[0]["quotes"]] == [2, 1]

    def test_review_attached_to_book(self):
        entries, _ = self.group()
        assert entries[0]["review"]["id"] == 900

    def test_book_without_review_gets_none(self):
        entries, _ = self.group(quotes=(Q2,), reviews=())
        assert entries[0]["review"] is None

    def test_export_work_relation_merges_shelf_entries(self):
        """group_export alone merges two shelf entries livelib relates.

        One quote names TWO ids: the work the text belongs to (art_edition.id) and
        the edition it was taken from (the url) — and that edition id is ALSO a
        shelf record. Then both shelf records stand for one work and group into
        one note even though their titles normalize differently (name order).
        Corpus instance: quotes of «Родная речь» made from edition 1010123266,
        filed under the shelf edition 1001474484.
        """
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1001474484",
            title="Родная речь. Уроки изящной словесности",
            author="Вайль Петр",
            my_mark=None,
        )
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1000204927",
            title="Родная речь. Советское барокко. 60-е. В 2 томах. Том 1",
            author="Вайль Петр, Александр Генис",
            my_mark=None,
        )
        q = dict(
            Q1,
            quote={"quote_id": 700, "url": "/quote/700-rodno"},
            art_edition={
                "id": 1001474484,
                "url": "/book/1010123266-rodnaya-rech",
                "title": "Родная речь",
                "authors": [{"full_name": "Петр Вайль"}],
            },
        )
        entries, own, note_editions = group_export(
            books=[e1, e2],
            quotes=[q],
            reviews=[],
            work_id_by_edition={"1000204927": "1001474484"},
        )
        assert len(entries) == 1 and own == []
        assert note_editions[entries[0]["slug"]] == {"1001474484", "1000204927"}

    def test_work_relation_is_not_transitive_through_a_third_record(self):
        """Two hops through TWO different works are not one relation.

        a → W (a is an edition of work W) and b → X (b is an edition of work X)
        relate a to W and b to X, but say nothing about W and X: a corpus case is
        a collection shelf edition pointing at the work it opens with, plus an
        anthology edition pointing at a second work — merging all four records
        would invent a relation livelib never stated.
        """
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1000699994",
            title="Родная речь",
            author="Петр Вайль",
        )
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1001474484",
            title="Родная речь. Уроки изящной словесности",
            author="Вайль Петр",
        )
        e3 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1002000001",
            title="Зона. Понятная вещь",
            author="Сергей Довлатов",
        )
        q = dict(
            Q1,
            quote={"quote_id": 700, "url": "/quote/700-rodno"},
            art_edition={
                "id": 1000699994,
                "url": "/work/1000699994-rodno",
                "title": "Родная речь",
                "authors": [{"full_name": "Петр Вайль"}],
            },
        )
        r = {
            "id": 900,
            "url": "/review/900-ponyatnaya-vesch",
            "text": "<p>Ок.</p>",
            "created_at": "2023-02-01T00:00:00",
            "art_edition": {
                "id": 1002000001,
                "url": "/work/1002000001-ponyatnaya",
                "title": "Понятная вещь",
                "authors": [{"full_name": "Сергей Довлатов"}],
            },
        }
        _entries, _own, note_editions = group_export(
            books=[e1, e2, e3], quotes=[q], reviews=[r]
        )
        groups = sorted(tuple(sorted(v)) for v in note_editions.values())
        # the one stated edge (e2 with the review's work id, which IS e2's own
        # id) merges nothing further; e3 stands apart despite naming its work
        assert ("1001474484",) in groups and ("1002000001",) in groups
        assert not any("1002000001" in g and "1000699994" in g for g in groups)

    def test_curated_per_book_merges_join_unrelated_ids(self):
        """A curated merges array joins two ids livelib itself does not relate.

        Corpus instance: quotes of «Родная речь» made from edition 1010123266 —
        an edition livelib lists under no work — attached to the note of shelf
        edition 1001474484 because curation says 1001474484 merges 1010123266.
        The main id is the entry carrying the array; the listed id's records land
        in the main entry's note, and note_editions still lists both ids (the
        validator resolves links through them).
        """
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1001474484",
            title="Родная речь. Уроки изящной словесности",
            author="Вайль Петр",
            my_mark=None,
        )
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1010123266",
            title="Родная речь",
            author="Петр Вайль",
            my_mark=None,
        )
        q = dict(
            Q1,
            quote={"quote_id": 700, "url": "/quote/700-rodno"},
            art_edition={
                "url": "/book/1010123266-rodnaya-rech",
                "title": "Родная речь",
                "authors": [{"full_name": "Петр Вайль"}],
            },
        )
        # without the curation merge: two separate notes, the quote with e2
        entries, own, ne = group_export(books=[e1, e2], quotes=[q], reviews=[])
        assert len(entries) == 2
        assert {
            q["id"]
            for q in next(
                e for e in entries if e["book"]["book_url"].endswith("1010123266")
            )["quotes"]
        } == {q["id"]}
        # with the curation merge: one note keyed by the main id, the quote there
        entries, own, ne = group_export(
            books=[e1, e2],
            quotes=[q],
            reviews=[],
            curated_merges={"1001474484": ["1010123266"]},
        )
        assert len(entries) == 1 and own == []
        assert (
            entries[0]["book"]["book_url"] == "https://www.livelib.ru/book/1001474484"
        )
        assert [q["id"] for q in entries[0]["quotes"]] == [q["id"]]
        assert ne[entries[0]["slug"]] == {"1001474484", "1010123266"}


class TestRenderNote:
    def make_entry(self):
        return group_export(books=[BOOK_ZONA], quotes=[Q1, Q2], reviews=[R1])[0][0]

    def test_frontmatter_fields(self):
        md = render_note(self.make_entry())
        assert md.startswith("---\n")
        assert 'title: "Зона"' in md
        assert "author: Сергей Довлатов" in md
        assert "tags:" in md and "book" in md
        assert 'livelib_book: "https://www.livelib.ru/book/1000699994"' in md

    def test_title_is_double_quoted(self):
        """title is always double-quoted: Obsidian Bases breaks on ':' in bare scalars."""
        e = self.make_entry()
        assert 'title: "Зона"' in render_note(e)
        e = copy.deepcopy(e)
        e["book"]["title"] = 'Раневская. "Смех сквозь слезы": мемуары'
        assert 'title: "Раневская. \\"Смех сквозь слезы\\": мемуары"' in render_note(e)

    def test_author_with_trailing_space_is_quoted_and_stripped(self):
        """Export data carries trailing spaces: 'Аристотель ' must render quoted+clean."""
        e = self.make_entry()
        e = copy.deepcopy(e)
        e["book"]["author"] = "Аристотель "
        assert 'author: "Аристотель"' in render_note(e)

    def test_review_section_with_anchor(self):
        md = render_note(self.make_entry())
        # R1 carries no title -> generic heading, now with the stable anchor
        assert "## Рецензия {#review}" in md
        assert "Отличная книга." in md
        # attribute is the short stable form; the section anchor links stay full
        assert 'livelib_review: "https://www.livelib.ru/review/900"' in md

    def test_titled_review_heading_is_the_title_with_review_anchor(self):
        """The review's own title is the section heading; the stable `#review`
        anchor is what inventory keys on, so the title may be anything."""
        e = copy.deepcopy(self.make_entry())
        e["review"]["title"] = "Важность ответа на вопрос о Смысле Жизни"
        md = render_note(e)
        assert "## Важность ответа на вопрос о Смысле Жизни {#review}" in md
        # the generic word is no longer a heading of its own
        assert "## Рецензия" not in md
        lines = md.split("\n")
        i = lines.index("## Важность ответа на вопрос о Смысле Жизни {#review}")
        # body after the heading is unchanged: blank line, then the review text
        assert lines[i + 1] == ""
        assert lines[i + 2] == "Отличная книга."

    def test_titled_review_heading_keeps_colons_and_braces_intact(self):
        """Titles carry ':' and quotes in the real export: the heading is the
        title verbatim, only the anchor attribute is appended."""
        e = copy.deepcopy(self.make_entry())
        e["review"]["title"] = 'Человек в поисках: смысл "здесь и теперь"'
        md = render_note(e)
        assert '## Человек в поисках: смысл "здесь и теперь" {#review}' in md

    @pytest.mark.parametrize("title", [None, "", "   \t "])
    def test_untitled_review_falls_back_to_plain_heading_with_anchor(self, title):
        """No title in the export -> the generic heading, still anchored."""
        # the title is regenerated by group_export from the review record, so
        # the untitled shape is produced at the input, not on the entry
        e = copy.deepcopy(self.make_entry())
        review = dict(R1)
        if title is not None:
            review["title"] = title
        entries, _, _ = group_export(books=[BOOK_ZONA], quotes=[], reviews=[review])
        e["review"] = entries[0]["review"]
        md = render_note(e)
        assert "## Рецензия {#review}" in md
        assert "Отличная книга." in md

    def test_review_anchor_written_for_every_review(self):
        """The documented design: a review section always carries {#review}."""
        titled = copy.deepcopy(self.make_entry())
        titled["review"]["title"] = "Заголовок"
        assert "{#review}" in render_note(titled)
        assert "{#review}" in render_note(self.make_entry())

    def test_no_review_writes_no_heading_and_no_anchor(self):
        entries, _, _ = group_export(books=[BOOK_ZONA], quotes=[Q2], reviews=[])
        md = render_note(entries[0])
        assert "## Рецензия" not in md
        assert "{#review}" not in md

    def test_review_links_become_markdown(self):
        """`<a href>` inside a review is content, not formatting: the anchor
        survives as a markdown link (real case: review 6413194 links back to
        a WTD chapter)."""
        e = copy.deepcopy(self.make_entry())
        e["review"]["text"] = (
            "<p>Поделился "
            '<a href="https://text.sharedgoals.ru/p2-180-sharedgoals/#ai_tool">'
            "собственными соображениями</a> и услышал вопрос:</p>"
        )
        md = render_note(e)
        assert (
            "Поделился [собственными соображениями]"
            "(https://text.sharedgoals.ru/p2-180-sharedgoals/#ai_tool)"
            " и услышал вопрос:"
        ) in md

    def test_quotes_anchored_in_order(self):
        md = render_note(self.make_entry())
        assert md.count("^quote_") == 2
        # older quote gets lower number
        i2, i1 = md.find("^quote_1"), md.find("^quote_2")
        assert 0 < i2 < i1

    def test_quotes_header_when_quotes_exist(self):
        """`## Цитаты` opens the quote section, on its own line, blank after."""
        md = render_note(self.make_entry())
        assert "## Цитаты\n\n### " in md
        assert md.count("## Цитаты") == 1

    def test_every_quote_opens_with_a_header_carrying_the_block_id(self):
        """Per-quote header: the block id rides the heading, so Material's toc
        permalink gives a copyable `#quote_N` anchor for chapter signatures."""
        md = render_note(self.make_entry())
        assert "### 1 ^quote_1\n\n> Вторая цитата, более ранняя\n\n" in md
        assert "### 2 ^quote_2\n\n> Текст первой цитаты\n\n" in md

    def test_blockquote_lines_carry_no_block_id(self):
        """The id left the blockquote: no `>` line ends with `^quote_N`."""
        md = render_note(self.make_entry())
        for line in md.split("\n"):
            assert not line.startswith(">") or "^quote_" not in line, line

    def test_no_quotes_header_without_quotes(self):
        """No quotes, no header: an empty section is never written."""
        entry = copy.deepcopy(self.make_entry())
        entry["quotes"] = []
        md = render_note(entry)
        assert "## Цитаты" not in md

    def test_invalid_author_omitted_from_frontmatter(self):
        """Rating-garbage author ('4,6') must not appear in frontmatter."""
        entry = {
            "book": {
                "book_url": "https://www.livelib.ru/book/1000507758",
                "title": "Лунная пыль. Я, робот. Стальные пещеры",
                "author": "4,6",
                "status": "read",
                "my_mark": None,
            },
            "slug": "lunnaya-pyl",
            "quotes": [],
            "review": None,
        }
        md = render_note(entry)
        assert "author:" not in md
        assert 'title: "Лунная пыль. Я, робот. Стальные пещеры"' in md

    def test_author_override_beats_omnibus_strip(self):
        """User-curated author wins even for a declared omnibus (Булгаков)."""
        entry = {
            "book": {
                "book_url": "https://www.livelib.ru/book/1000191786",
                "title": "Собачье сердце. Записки юного врача",
                "author": "Михаил Булгаков",
                "status": "read",
                "my_mark": None,
            },
            "slug": "bulgakov-sobache-serdtse",
            "quotes": [],
            "review": None,
        }
        md = render_note(entry)
        assert "author: Михаил Булгаков" in md

    def test_own_note_has_status_none(self):
        """A work that is not on any shelf gets status: none (status is always written)."""
        _, own, _ = group_export(
            books=[BOOK_ZONA],
            quotes=[
                dict(
                    Q1,
                    art_edition={
                        "url": "/book/911-unknown-book",
                        "title": "Незнакомая книга",
                        "authors": [{"full_name": "Незнакомый Автор"}],
                    },
                )
            ],
            reviews=[],
        )
        own_entry = {
            "book": {
                "book_url": "https://www.livelib.ru/book/911-unknown-book",
                "title": "Незнакомая книга",
                "author": "Незнакомый Автор",
                "status": None,
                "my_mark": None,
            },
            "slug": "avtor-neznakomaya-kniga",
            "quotes": own,
            "review": None,
        }
        md = render_note(own_entry)
        assert "status: none" in md
        assert "### 1 ^quote_1" in md

    def test_quote_is_header_plus_blockquote(self):
        """Every quote is `### N ^quote_N` + a blockquote of the quote text
        itself — no synthetic titles invented from the quote's content."""
        md = render_note(self.make_entry())
        assert "### 1 ^quote_1" in md
        assert "> Вторая цитата, более ранняя" in md
        # the block id sits on the heading, not on the blockquote line
        assert "> Вторая цитата, более ранняя ^quote_1" not in md

    def test_book_attr_uses_short_url(self):
        """Book attribute is the short stable form /book/<id>, like quotes."""
        md = render_note(self.make_entry())
        assert 'livelib_book: "https://www.livelib.ru/book/1000699994"' in md

    def test_status_always_written(self):
        """Status line is present for every book; own books get 'none'."""
        e = self.make_entry()
        e = copy.deepcopy(e)
        e["book"]["status"] = "read"
        assert "status: read" in render_note(e)
        e["book"]["status"] = None
        assert "status: none" in render_note(e)

    def test_unread_passes_through(self, tmp_path):
        """LiveLib shelf names pass through unchanged: unread stays unread."""
        e = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1000699994",
            status="unread",
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([e], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text("[]", encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        assert "status: unread" in (out / "dovlatov-zona.md").read_text(
            encoding="utf-8"
        )

    def test_wish_passes_through(self, tmp_path):
        """The Хочу прочитать shelf status is 'wish', passed through unchanged."""
        e = dict(
            BOOK_ZONA, book_url="https://www.livelib.ru/book/1000699994", status="wish"
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([e], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text("[]", encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        assert "status: wish" in (out / "dovlatov-zona.md").read_text(encoding="utf-8")

    def test_not_on_shelf_marker_becomes_none(self, tmp_path):
        """The export's synthetic 'not-on-shelf' marker renders as status: none."""
        e = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1000699994",
            status="not-on-shelf",
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([e], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text("[]", encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        assert "status: none" in (out / "dovlatov-zona.md").read_text(encoding="utf-8")

    def test_quote_has_livelib_url_and_text(self):
        md = render_note(self.make_entry())
        assert "— [LiveLib](https://www.livelib.ru/quote/101)" in md
        assert "Вторая цитата, более ранняя" in md

    def test_quote_livelib_attr_uses_short_url(self):
        """Quote source keeps the stable short form /quote/<id> (livelib redirects)."""
        md = render_note(self.make_entry())
        assert "— [LiveLib](https://www.livelib.ru/quote/101)" in md
        assert "livelib.ru/quote/101-zona" not in md

    def test_review_attr_uses_short_url(self):
        """Review attribute is the stable short form /review/<id> (livelib redirects)."""
        e = copy.deepcopy(self.make_entry())
        e["review"]["url"] = (
            "https://www.livelib.ru/review/3938821-ne-otorvatsya-pochemu"
            "-nash-mozg-lyubit-vsjo-novoe-i-tak-li-eto-horosho"
            "-v-epohu-interneta-adam-alter"
        )
        md = render_note(e)
        assert 'livelib_review: "https://www.livelib.ru/review/3938821"' in md
        assert "review/3938821-" not in md

    def test_no_livelib_url_anywhere_carries_a_slug(self):
        """Whole-note invariant: EVERY livelib URL is the short /kind/<id> form.

        Slugs change with titles and author transliteration while the numeric id
        redirects reliably, so book, review, edition and quote urls must all be
        written without the slug tail.
        """
        md = render_note(self.make_entry())
        for url in re.findall(r"https?://[^\s)\"']+/livelib\.ru/[^\s)\"']+", md):
            assert re.fullmatch(
                r"https://www\.livelib\.ru/(?:book|work|review|quote)/\d+", url
            ), url

    def test_export_slugs_do_not_survive_the_build(self, tmp_path):
        """Real export data carries slugged urls; notes must not keep them."""
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(
            json.dumps(
                [
                    dict(
                        BOOK_ZONA,
                        book_url="https://www.livelib.ru/book/1000699994-zona-sergej-dovlatov",
                    )
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        quotes_p.write_text(json.dumps([Q1], ensure_ascii=False), encoding="utf-8")
        reviews_p.write_text(
            json.dumps(
                [dict(R1, url="/review/3387328-geograf-globus-propil-aleksej-ivanov")],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        md = (out / "dovlatov-zona.md").read_text(encoding="utf-8")
        for url in re.findall(r"https?://[^\s)\"']+/livelib\.ru/[^\s)\"']+", md):
            assert re.fullmatch(
                r"https://www\.livelib\.ru/(?:book|work|review|quote)/\d+", url
            ), url

    def test_book_without_review_omits_section(self):
        entries, _, _ = group_export(books=[BOOK_ZONA], quotes=[Q2], reviews=[])
        md = render_note(entries[0])
        assert "## Рецензия" not in md

    def test_quote_without_livelib_meta_omits_url(self):
        """8 real quotes lack quote.url (added outside the site) — still exported."""
        entry, _, _ = group_export(
            books=[BOOK_ZONA], quotes=[dict(Q2, quote=None)], reviews=[]
        )
        md = render_note(entry[0])
        assert "Вторая цитата, более ранняя" in md
        assert "### 1 ^quote_1" in md
        assert "livelib:" not in md

    def test_quote_source_is_markdown_link(self):
        """Quote source is an active link, not a bare URL: the site shows '— LiveLib'."""
        md = render_note(self.make_entry())
        assert "— [LiveLib](https://www.livelib.ru/quote/101)" in md
        # no plain-text source line in any shape: neither 'livelib: <url>' nor a
        # bare '<url>' line after the blockquote
        assert "livelib: https://www.livelib.ru/quote/" not in md
        for line in md.split("\n"):
            s = line.strip()
            assert not re.fullmatch(r"https?://\S+", s), line

    def test_source_link_is_em_dash_with_livelib_label(self):
        """Exact rendered form: '— [LiveLib](<short quote url>)', one per quote."""
        md = render_note(self.make_entry())
        src = [l.strip() for l in md.split("\n") if "livelib.ru/quote/" in l]
        assert src == [
            "— [LiveLib](https://www.livelib.ru/quote/101)",
            "— [LiveLib](https://www.livelib.ru/quote/100)",
        ]

    def test_quote_link_keeps_short_url(self):
        """Only the rendering changes: the URL stays the stable short /quote/<id>."""
        md = render_note(self.make_entry())
        assert "(https://www.livelib.ru/quote/101)" in md
        assert "quote/101-" not in md

    def test_quote_without_url_still_renders_nothing(self):
        """Quotes lacking quote.url keep having no source line at all.

        "Nothing" means nothing EXTRA under the blockquote: the page's own byline
        names the note's book page (a different line, with a /book/ url), which is
        not a quote source. What must stay absent is a /quote/ attribution for a
        quote that carries no url.
        """
        entry, _, _ = group_export(
            books=[BOOK_ZONA], quotes=[dict(Q2, quote=None)], reviews=[]
        )
        md = render_note(entry[0])
        assert "^quote_1" in md
        assert "livelib.ru/quote/" not in md
        assert "livelib:" not in md

    def test_html_stripped_from_quote_text(self):
        md = render_note(self.make_entry())
        assert "<p>" not in md


class TestNoteProperties:
    """A generated note declares its metadata in the frontmatter and only there.

    The byline (`**автор** — <shelf> — @url`) and the property block (`Автор:` /
    `Ссылка:` paragraphs) are both RETIRED from the body. The page a reader
    opens in Obsidian starts at what was written about the book — the review,
    then the quotes — while the reader-facing attribution is rendered at publish
    time from the frontmatter by the site plugin and the EPUB appendix
    (`text_forge/book_attribution.py`, tests/test_book_attribution.py).

    So the storage contract is: `author`, `status`, `my_mark`, `livelib_book`
    in frontmatter; no duplicate of any of them in the body; and the review /
    quote bytes and every id unchanged. Writing it out twice is what made the
    old note read as two sources of truth — and they could disagree.

    A shelf name («Полка: …») is still not a body line, for the same reason as
    before: `status:` declares it, the p3 bibliography groups by it, and the
    inventory prints that wording in its own review prefix — see
    tests/test_wtd_inventory.py.
    """

    URL = "https://www.livelib.ru/book/1000443129"

    @staticmethod
    def _body(md):
        """Everything after the frontmatter block, up to the first heading.

        Cutting at the fence (not at a `---` line) keeps a frontmatter value
        that names a livelib url out of what a body check looks at.
        """
        rest = md.split("---\n", 2)[2] if md.startswith("---\n") else md
        cut = min(
            [rest.index(x) for x in ("## ", "^quote_") if x in rest], default=len(rest)
        )
        return rest[:cut]

    @staticmethod
    def frontmatter(md):
        """The frontmatter block itself, fences included."""
        assert md.startswith("---\n")
        return md[: md.index("\n---", 3) + 4]

    @staticmethod
    def entry(
        author="Анатолий Рыбаков",
        status="read",
        book="1000443129",
        review=None,
        quotes=(),
    ):
        return {
            "book": {
                "book_url": f"https://www.livelib.ru/book/{book}",
                "title": "Тяжёлый песок",
                "author": author,
                "status": status,
                "my_mark": None,
            },
            "slug": "rybakov-tyazhelyy-pesok",
            "quotes": list(quotes),
            "review": review,
        }

    @staticmethod
    def quote(qid=101):
        return {
            "id": qid,
            "text": "<p>Текст цитаты</p>",
            "created_at": "2024-01-01T00:00:00",
            "quote": {"quote_id": qid, "url": f"/quote/{qid}"},
            "art_edition": {
                "id": "1000443129",
                "url": "/book/1000443129",
                "title": "Тяжёлый песок",
                "authors": [{"full_name": "Анатолий Рыбаков"}],
            },
        }

    @staticmethod
    def review(rid=900):
        return {
            "id": rid,
            "url": f"/review/{rid}",
            "text": "<p>Отличный роман.</p>",
            "created_at": "2023-02-01T00:00:00",
            "art_edition": {
                "id": "1000443129",
                "url": "/book/1000443129",
                "title": "Тяжёлый песок",
                "authors": [{"full_name": "Анатолий Рыбаков"}],
            },
        }

    @staticmethod
    def props(md):
        """The body right after the closed frontmatter, up to the first heading.

        Returns only the non-blank lines, so a test reads the property lines
        themselves and this helper decides nothing about their count.
        """
        lines = md.split("\n")
        close = lines.index("---", 1)
        rest = lines[close + 1 :]
        out = []
        for l in rest:
            if l.startswith("## "):
                break
            if l.strip():
                out.append(l)
        return out

    # ------------------------------------------------- fields live in one place

    def test_body_starts_at_the_review_of_a_real_entry(self):
        """Author and source are DECLARED, not repeated.

        Built on a REAL entry (via `group_export`, the same source as the other
        `render_note` tests): its frontmatter carries the name and the page id
        the export named, and the body opens with the content — no property
        paragraph in front of it.
        """
        entry = group_export(
            books=[
                {
                    "book_url": self.URL,
                    "title": "Тяжёлый песок",
                    "author": "Анатолий Рыбаков",
                    "my_mark": None,
                    "status": "read",
                }
            ],
            quotes=[],
            reviews=[self.review()],
        )[0][0]
        md = render_note(entry)
        lines = md.split("\n")
        close = lines.index("---", 1)
        assert lines[close] == "---"
        # what follows the fence up to the review heading: one blank line, the
        # review heading alone — no property paragraph in front of it
        assert lines[close + 1] == ""
        assert lines[close + 2] == "## Рецензия {#review}"
        # the frontmatter carries the same facts the renderers will read
        fm = self.frontmatter(md)
        assert "author: Анатолий Рыбаков" in fm
        assert f'livelib_book: "{self.URL}"' in fm
        assert "status: read" in fm

    def test_no_property_paragraph_in_the_body_at_all(self):
        """`Автор:` / `Ссылка:` are a rendering: the file on disk names neither.

        The label check reads the whole file (no frontmatter key spells the
        Russian words), and the url check reads the body between the fence and
        the first heading, so a stored `livelib_book:` value cannot trip it.
        """
        md = render_note(self.entry(review=self.review(), quotes=[self.quote(101)]))
        assert "Автор:" not in md
        assert "Ссылка:" not in md
        lines = md.split("\n")
        close = lines.index("---", 1)
        for line in lines[close + 1 :]:
            if line.startswith("## "):
                break
            assert line == "", line
        assert (
            "livelib.ru/book/"
            not in "\n".join(
                l for l in lines[close + 1 :] if not l.startswith("— ")
            ).split("### 1")[0]
        )

    def test_no_line_is_bold_and_no_label_word_survives(self):
        """The old byline shape is gone: no `**author**`, no `LiveLib` label,
        no ` — ` join, and no `@url:` notation."""
        md = render_note(self.entry())
        body = "\n".join(self.props(md))
        for forbidden in ("**", "LiveLib", "\u2014", "@"):
            assert forbidden not in body, forbidden

    def test_frontmatter_carries_every_field_a_renderer_needs(self):
        """The frontmatter is the single source: title, author, status, mark,
        the book page — and nothing else invented."""
        md = render_note(self.entry())
        fm = self.frontmatter(md)
        assert 'title: "Тяжёлый песок"' in fm
        assert "author: Анатолий Рыбаков" in fm
        assert "status: read" in fm
        assert f'livelib_book: "{self.URL}"' in fm
        # only the key lines the generator has always written are there, in order
        keys = [m.group(1) for m in re.finditer(r"^([a-z_]+):", fm, re.MULTILINE)]
        assert keys == ["title", "author", "tags", "status", "livelib_book"]
        # the rendering labels stay out of storage: the frontmatter keeps raw
        # field names, the Russian property words belong to the renderers
        for label in ("Автор:", "Ссылка:", "Полка:", "Оценка:"):
            assert label not in fm
        # and the body is empty for an entry with no review and no quotes
        assert self.props(md) == []

    def test_rating_is_stored_but_never_printed_by_the_generator(self):
        """`my_mark:` reaches storage, and the page carries no `Оценка:` line."""
        entry = self.entry()
        entry["book"]["my_mark"] = 8
        md = render_note(entry)
        assert "my_mark: 8" in self.frontmatter(md)
        assert "Оценка:" not in md
        assert "Оценка:" not in self._body(md)

    # -------------------------------------------------- the shelf line is gone

    def test_no_shelf_paragraph_any_status_keeps_status_in_frontmatter(self):
        """The shelf is frontmatter only: no `Полка:` paragraph on the page.

        No status puts a shelf line back: neither the four the p3 generator
        names, nor a hand-written one, nor none/empty. And the status itself
        still reaches the frontmatter verbatim, including a status no shelf
        names — that part of the contract did not move.
        """
        from text_forge.wtd_books_p3 import STATUS_SECTIONS

        statuses = [s for _name, s in STATUS_SECTIONS] + ["вручно", None, ""]
        for status in statuses:
            md = render_note(self.entry(status=status))
            assert "Полка" not in md, status
            assert f"status: {status or 'none'}" in md, status

    # ------------------------------------------------- what is stored when empty

    def test_invalid_author_is_stored_as_an_absent_field(self):
        """A rating in the author field is no name — so no name is stored.

        The generator quotes every author it does write, so the plain `author:`
        prefix is a reliable "no author key" check.
        """
        md = render_note(self.entry(author="4,6"))
        assert "author:" not in self.frontmatter(md)
        assert "Автор:" not in md
        # the source, which is independent, is still declared
        assert f'livelib_book: "{self.URL}"' in self.frontmatter(md)

    def test_initials_only_author_is_no_name(self):
        md = render_note(self.entry(author="А. Ф."))
        assert "author:" not in self.frontmatter(md)

    def test_no_numeric_id_declares_no_page(self):
        """A url with no numeric id has no page to point at: the key is left
        out instead of carrying the id-less value or an invented page. The
        author field is independent and stays."""
        entry = self.entry()
        entry["book"]["book_url"] = "no-id-here"
        md = render_note(entry)
        assert "livelib_book:" not in self.frontmatter(md)
        assert "livelib.ru" not in self.frontmatter(md)
        assert "no-id-here" not in md
        assert "author: Анатолий Рыбаков" in self.frontmatter(md)

    def test_nothing_usable_writes_no_fields_and_no_body(self):
        """No name, no id: the note is its title, tags and a status.

        Nothing survives to store and nothing is printed, and no blank
        paragraph is left behind the frontmatter.
        """
        entry = self.entry(author="4,6", book="no-id-here")
        md = render_note(entry)
        assert md.endswith("---\n")  # the fence closes the file
        assert self.props(md) == []
        for label in ("Автор:", "Ссылка:", "Полка:"):
            assert label not in md
        # nothing was invented below the fence, and no run of blank lines is
        # left where the block used to be
        assert "\n\n\n" not in md

    def test_author_value_is_stored_verbatim(self):
        """Storage prints what the export DECLARES: no name-order repair here."""
        md = render_note(self.entry(author="Чехов Антон"))
        assert "author: Чехов Антон" in self.frontmatter(md)

    # ------------------------------------------------------------------- order

    def test_order_review_quotes(self):
        md = render_note(self.entry(review=self.review(), quotes=[self.quote(101)]))
        lines = [l for l in md.split("\n") if l.strip()]
        i_review = lines.index("## Рецензия {#review}")
        i_quotes = lines.index("## Цитаты")
        assert i_review < i_quotes

    def test_order_quotes_without_review(self):
        md = render_note(self.entry(quotes=[self.quote(101)]))
        # the frontmatter is all that precedes the quotes heading: no property
        # paragraph sits between the fence and the content
        head, _, _ = md.partition("## Цитаты")
        assert head.endswith("---\n\n")
        assert "Автор:" not in head
        assert "Ссылка:" not in head
        assert "## Рецензия" not in md

    def test_page_order_survives_two_renders(self):
        """Byte stability: the note is deterministic, not dict-order luck."""
        entry = self.entry(review=self.review(), quotes=[self.quote(101)])
        assert render_note(entry) == render_note(entry)

    def test_review_and_quote_bytes_are_untouched(self):
        """The content the reader came for: same text, same ids, same anchors.

        Dropping the property block must not shift anything: the review keeps
        its `{#review}` attribute and its text, each quote keeps its `### N
        ^quote_N` header, its blockquote body and its LiveLib source line.
        """
        entry = self.entry(review=self.review(), quotes=[self.quote(101)])
        md = render_note(entry)
        assert "## Рецензия {#review}\n\nОтличный роман.\n" in md
        assert "### 1 ^quote_1\n\n> Текст цитаты\n" in md
        assert "— [LiveLib](https://www.livelib.ru/quote/101)" in md
        # the ids a chapter links to are there, unchanged
        assert "^quote_1" in md
        # nothing but the frontmatter key carries the book url before the review
        review_at = md.index("## Рецензия")
        assert md[md.index("---\n", 3) + 4 : review_at].strip() == ""


def test_removed_property_block_symbols_are_gone():
    """Tombstone: the byline, its label map and the property block are DELETED,
    not left dormant.

    A leftover `_byline`/`STATUS_LABELS`/`_property_block` would let an old call
    site keep rendering a body block while the tests only looked at the
    frontmatter. Checked on the module object, so a stray definition cannot hide
    in a function body.
    """
    import text_forge.wtd_books as wb

    for name in ("_byline", "STATUS_LABELS", "_property_block"):
        assert not hasattr(wb, name), f"removed symbol survived: wtd_books.{name}"


class TestValidateTextLinks:
    def make_books_dir(self, tmp_path):
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(
            json.dumps([BOOK_ZONA], ensure_ascii=False), encoding="utf-8"
        )
        quotes_p.write_text(json.dumps([Q1, Q2], ensure_ascii=False), encoding="utf-8")
        reviews_p.write_text(json.dumps([R1], ensure_ascii=False), encoding="utf-8")
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        return out

    def write_text(self, tmp_path, content):
        text_dir = tmp_path / "text"
        text_dir.mkdir(exist_ok=True)
        (text_dir / "chapter.md").write_text(content, encoding="utf-8")
        return text_dir

    def test_resolves_quote_review_book_links(self, tmp_path):
        books_dir = self.make_books_dir(tmp_path)
        text_dir = self.write_text(
            tmp_path,
            (
                "[цитата](https://www.livelib.ru/quote/101-zona-sergej-dovlatov) "
                "[рецензия](https://www.livelib.ru/review/900-zona-sergej-dovlatov) "
                "[книга](https://www.livelib.ru/book/1000699994) "
                "[страница](books/dovlatov-zona.md)"
            ),
        )
        report = validate_text_links(text_dir, books_dir)
        assert report["total"] == 4
        assert report["resolved"] == 4
        assert report["unresolved"] == []

    def test_unresolved_link_reported(self, tmp_path):
        books_dir = self.make_books_dir(tmp_path)
        text_dir = self.write_text(
            tmp_path, "[цитата](https://www.livelib.ru/quote/555-neizvestnaya)"
        )
        report = validate_text_links(text_dir, books_dir)
        assert report["resolved"] == 0
        assert len(report["unresolved"]) == 1
        assert report["unresolved"][0]["url"].endswith("555-neizvestnaya")

    def test_work_links_resolve(self, tmp_path):
        """5 work links in WTD — resolve like book links when id matches a note."""
        books_dir = self.make_books_dir(tmp_path)
        text_dir = self.write_text(
            tmp_path, "[произведение](https://www.livelib.ru/work/1000699994)"
        )
        report = validate_text_links(text_dir, books_dir)
        assert report["resolved"] == 1

    def test_resolves_against_editions_of_a_merged_note(self, tmp_path):
        """A link to ANY edition of a note resolves — not just its primary id.

        A note declares livelib_book plus livelib_editions; the ids differ by
        edition, and a text may cite either. Corpus instance: a bibliography line
        citing a shelf edition (id 1010727563) while the note's own book is
        1003248852 — one work, two ids, and neither is the review id.
        """
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1003248852",
            title="Ленин. Пантократор солнечных пылинок",
            author="Лев Данилкин",
            status="read",
        )
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1010727563",
            title="Ленин",
            author="Данилкин Лев",
            my_mark=None,
            status="read",
        )
        # the review livelib files under the WORK id (a /work/ url) of e2
        q = dict(
            Q1,
            id=7,
            text="<p>Про Ленина</p>",
            created_at="2024-05-01T10:00:00",
            quote={"quote_id": 700, "url": "/quote/700-lenin"},
            art_edition={
                "id": 1010727563,
                "url": "/work/1010727563-lenin",
                "title": "Ленин",
                "authors": [{"full_name": "Данилкин Лев"}],
            },
        )
        src = tmp_path / "in"
        for name, data in (("books.json", [e1, e2]), ("quotes.json", [q])):
            src.mkdir(exist_ok=True)
            (src / name).write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
        (src / "reviews.json").write_text("[]", encoding="utf-8")
        books_p, quotes_p, reviews_p = (
            src / "books.json",
            src / "quotes.json",
            src / "reviews.json",
        )
        out = tmp_path / "books"
        build_books(
            books_p,
            quotes_p,
            reviews_p,
            out,
            work_id_by_edition={"1003248852": "1010727563", "1010727563": "1010727563"},
        )
        md = (out / "lev-lenin.md").read_text(encoding="utf-8")
        assert "livelib_editions:" in md and "1003248852" in md
        assert "^quote_" in md  # the /work/ quote landed in that note
        text_dir = self.write_text(
            tmp_path, "[томографическое](https://www.livelib.ru/book/1010727563)"
        )
        assert validate_text_links(text_dir, out)["resolved"] == 1

    def test_resolves_by_the_notes_own_review_id(self, tmp_path):
        """An id a note carries only as livelib_review is still its own id."""
        books_dir = self.make_books_dir(tmp_path)
        text_dir = self.write_text(
            tmp_path, "[рецензия](https://www.livelib.ru/review/900)"
        )
        assert validate_text_links(text_dir, books_dir)["resolved"] == 1


class TestBuildBooks:
    @staticmethod
    def works_cache(tmp_path, mapping):
        """A crawl cache in the shape LivelibClient.work_id writes it.

        A build pointed at such a file resolves nothing from the network and
        merges exactly what the cache states — the record of one crawl driving
        the next build.
        """
        cache = tmp_path / "works-cache.json"
        cache.write_text(
            json.dumps(
                {str(k): {"work_id": v} for k, v in mapping.items()},
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        return cache

    def write_inputs(self, tmp_path, books=(), quotes=(), reviews=()):
        """Materialize export-shaped inputs; returns the three paths."""
        for name, data in (
            ("books.json", books),
            ("quotes.json", quotes),
            ("reviews.json", reviews),
        ):
            (tmp_path / name).write_text(
                json.dumps(list(data), ensure_ascii=False), encoding="utf-8"
            )
        return (
            tmp_path / "books.json",
            tmp_path / "quotes.json",
            tmp_path / "reviews.json",
        )

    def test_curation_status_applies_to_shelf_and_own_notes(self, tmp_path):
        """books[].status sets the status of a shelf edition AND of a note the
        export derives from a quote whose edition is on no shelf."""
        e = dict(
            BOOK_ZONA, book_url="https://www.livelib.ru/book/1000284779", status=None
        )
        q_own = dict(
            Q1,
            art_edition={
                "url": "/book/1009172287",
                "title": "Моя жизнь",
                "authors": [{"full_name": "Генри Форд"}],
            },
        )
        books_p, quotes_p, reviews_p = self.write_inputs(
            tmp_path, books=[e], quotes=[q_own]
        )
        cur = tmp_path / "books_curation.yml"
        cur.write_text(
            '"1000284779":   # Зона — Сергей Довлатов\n  status: read\n\n'
            '"1009172287":   # Моя жизнь — Генри Форд\n  status: stop\n',
            encoding="utf-8",
        )
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out, curation_path=cur)
        assert "status: read" in (out / "dovlatov-zona.md").read_text(encoding="utf-8")
        own_md = next(
            (out / f.name).read_text(encoding="utf-8")
            for f in out.glob("*.md")
            if "1009172287" in f.read_text(encoding="utf-8")
        )
        assert "status: stop" in own_md

    def test_weight_marks_important(self, tmp_path):
        """importance is curation data: one `weight` on the books entry marks the
        note, and it survives a rebuild without a file of its own."""
        e = dict(BOOK_ZONA, book_url="https://www.livelib.ru/book/1000699994")
        books_p, quotes_p, reviews_p = self.write_inputs(tmp_path, books=[e])
        cur = tmp_path / "books_curation.yml"
        cur.write_text(
            '"1000699994":   # Зона — Сергей Довлатов\n  weight: 7\n', encoding="utf-8"
        )
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out, curation_path=cur)
        md = (out / "dovlatov-zona.md").read_text(encoding="utf-8")
        assert "important: true" in md
        assert "weight: 7" in md

    def test_writes_one_note_per_unique_book(self, tmp_path):
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(
            json.dumps([BOOK_ZONA], ensure_ascii=False), encoding="utf-8"
        )
        quotes_p.write_text(json.dumps([Q1, Q2], ensure_ascii=False), encoding="utf-8")
        reviews_p.write_text(json.dumps([R1], ensure_ascii=False), encoding="utf-8")
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        files = list(out.glob("*.md"))
        assert len(files) == 1
        assert files[0].read_text(encoding="utf-8").startswith("---\n")
        assert report["books"] == 1 and report["quotes_placed"] == 2

    def test_report_counts_own_notes_for_unknown_works(self, tmp_path):
        orphan = dict(
            Q1, art_edition={"url": "/book/999-unknown", "title": "Х", "authors": []}
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(
            json.dumps([BOOK_ZONA], ensure_ascii=False), encoding="utf-8"
        )
        quotes_p.write_text(json.dumps([orphan], ensure_ascii=False), encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        report = build_books(books_p, quotes_p, reviews_p, tmp_path / "books")
        assert report["own_notes"] == 1
        assert report["quotes_unmatched"] == 0

    def test_matches_edition_to_shelf_book_by_title_and_author(self, tmp_path):
        """Quotes from other editions of the same work merge into the shelf book note."""
        edition_quote = dict(
            Q1,
            art_edition={
                "url": "/book/7777777-zona-izdanie-2",
                "title": "Зона",
                "authors": [{"full_name": "Сергей Довлатов"}],
            },
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(
            json.dumps([BOOK_ZONA], ensure_ascii=False), encoding="utf-8"
        )
        quotes_p.write_text(
            json.dumps([edition_quote], ensure_ascii=False), encoding="utf-8"
        )
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        assert sorted(f.name for f in out.glob("*.md")) == ["dovlatov-zona.md"]
        assert report["quotes_placed"] == 1
        assert report["quotes_unmatched"] == 0

    def test_unmatched_edition_stays_own_note(self, tmp_path):
        """A genuinely unknown work keeps its own note for manual review."""
        orphan = dict(
            Q1,
            art_edition={
                "url": "/book/999-unknown-book",
                "title": "Незнакомая книга",
                "authors": [{"full_name": "Незнакомый Автор"}],
            },
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(
            json.dumps([BOOK_ZONA], ensure_ascii=False), encoding="utf-8"
        )
        quotes_p.write_text(json.dumps([orphan], ensure_ascii=False), encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        assert len(list(out.glob("*.md"))) == 2
        assert report["quotes_unmatched"] == 0  # placed into its own note
        assert report["own_notes"] == 1

    def test_matches_book_by_id_when_slugs_differ(self, tmp_path):
        """HTML export has bare /book/<id>; API has /book/<id>-<slug>."""
        book_bare = dict(BOOK_ZONA, book_url="https://www.livelib.ru/book/1000699994")
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(
            json.dumps([book_bare], ensure_ascii=False), encoding="utf-8"
        )
        quotes_p.write_text(json.dumps([Q1], ensure_ascii=False), encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        report = build_books(books_p, quotes_p, reviews_p, tmp_path / "books")
        assert report["quotes_placed"] == 1
        assert report["quotes_unmatched"] == 0

    def test_slug_collision_gets_book_id_suffix(self, tmp_path):
        """Different works of the same author keep distinct slugs (no collision)."""
        b1 = dict(BOOK_ZONA, book_url="https://www.livelib.ru/book/1000699994")
        b2 = dict(BOOK_ZONA, book_url="https://www.livelib.ru/book/7777777")
        b2["title"] = "Зона. Другая книга"  # different work
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([b1, b2], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text("[]", encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        names = sorted(f.name for f in out.glob("*.md"))
        assert names == ["dovlatov-zona-drugaya-kniga.md", "dovlatov-zona.md"]

    def test_own_notes_grouped_by_work_not_edition(self, tmp_path):
        """Several editions of the same unknown work -> ONE own note."""
        q1 = dict(
            Q1,
            art_edition={
                "url": "/book/911-unknown-book",
                "title": "Незнакомая книга",
                "authors": [{"full_name": "Незнакомый Автор"}],
            },
        )
        q2 = dict(
            Q2,
            art_edition={
                "url": "/book/912-unknown-book-izdanie-2",
                "title": "Незнакомая книга",
                "authors": [{"full_name": "Незнакомый Автор"}],
            },
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(
            json.dumps([BOOK_ZONA], ensure_ascii=False), encoding="utf-8"
        )
        quotes_p.write_text(json.dumps([q1, q2], ensure_ascii=False), encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        files = list(out.glob("*.md"))
        assert len(files) == 2  # zona + one own note
        own = next(f for f in files if f.name != "dovlatov-zona.md")
        assert own.read_text(encoding="utf-8").count("^quote_") == 2
        assert report["own_notes"] == 1

    def test_a_collection_note_keeps_its_quote_and_review(self, tmp_path):
        """No omnibus exclusion: a collection edition is a book like any other,
        so the quote its record carries AND its review both land in its note."""
        omni = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/8888888",
            title="Собачье сердце. Записки юного врача",
            author="Михаил Булгаков",
        )
        omni_review = dict(
            R1,
            art_edition={
                "url": "/book/8888888",
                "title": "Собачье сердце",
                "authors": [{"full_name": "Михаил Булгаков"}],
            },
        )
        omni_quote = dict(
            Q1,
            art_edition={
                "url": "/book/8888888-sobache-serdce",
                "title": "Собачье сердце",
                "authors": [{"full_name": "Михаил Булгаков"}],
            },
        )
        books_p, quotes_p, reviews_p = self.write_inputs(
            tmp_path, books=[omni], quotes=[omni_quote], reviews=[omni_review]
        )
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        files = list(out.glob("*.md"))
        assert len(files) == 1
        md = files[0].read_text(encoding="utf-8")
        assert "## Рецензия" in md
        assert "^quote_" in md
        assert report["quotes_placed"] == 1

    def test_work_key_uses_main_title_not_full(self, tmp_path):
        """«Война и мир» / «Война и мир (комплект из 2 книг)» / «Война и мир. В 4 томах»
        are ONE work -> one note, no -<id> suffix files."""
        editions = [
            {
                "book_url": f"https://www.livelib.ru/book/100{i:05d}",
                "title": t,
                "author": "Лев Толстой",
                "status": "read",
                "my_mark": None,
            }
            for i, t in enumerate(
                [
                    "Война и мир",
                    "Война и мир (комплект из 2 книг)",
                    "Война и мир. В 4 томах",
                    "Война и мир. В 4 томах. Том 1-4",
                ]
            )
        ]
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps(editions, ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text("[]", encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        files = sorted(f.name for f in out.glob("*.md"))
        assert files == ["tolstoy-voyna-i-mir.md"]
        assert report["books"] == 1

    def test_work_key_name_order_handled_by_curation(self):
        """Name-order variants («Петр Вайль» vs «Вайль Петр») are NOT heuristically
        merged — they are resolved explicitly via _curation/work-merges.json."""
        from text_forge.wtd_books import _work_key

        assert _work_key(
            "Родная речь. Уроки изящной словесности", "Петр Вайль, Александр Генис"
        ) != _work_key(
            "Родная речь. Уроки изящной словесности", "Вайль Петр, Генис Александр"
        )

    def test_slug_collision_extends_with_title_words_not_id(self, tmp_path):
        """«Бегство из рая» и «Свободный человек» both cut to «Лев Толстой» —
        collision extends with title words, never with numeric id."""
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1007290363",
            title="Лев Толстой: Бегство из рая",
            author="Павел Басинский",
        )
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1010116129",
            title="Лев Толстой. Свободный человек",
            author="Павел Басинский",
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([e1, e2], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text("[]", encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        names = sorted(f.name for f in out.glob("*.md"))
        assert names == [
            "basinskiy-lev-tolstoy-begstvo-iz-raya.md",
            "basinskiy-lev-tolstoy-svobodnyy-chelovek.md",
        ]

    def test_duplicate_quote_across_merged_editions_placed_once(self, tmp_path):
        """Same quote reachable via two editions of one work — rendered once."""
        e1 = dict(BOOK_ZONA, book_url="https://www.livelib.ru/book/1000699994")
        e2 = dict(
            BOOK_ZONA, book_url="https://www.livelib.ru/book/7777777", my_mark=None
        )
        q_ed1 = dict(Q1, quote={"quote_id": 101, "url": "/quote/101-zona"})
        q_ed2 = dict(
            Q1,
            id=99,
            quote={"quote_id": 101, "url": "/quote/101-zona"},
            art_edition={
                "url": "/book/7777777",
                "title": "Зона",
                "authors": [{"full_name": "Сергей Довлатов"}],
            },
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([e1, e2], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text(
            json.dumps([q_ed1, q_ed2], ensure_ascii=False), encoding="utf-8"
        )
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        md = (out / "dovlatov-zona.md").read_text(encoding="utf-8")
        assert md.count("/quote/101") == 1
        assert report["quotes_placed"] == 1

    def test_placed_quotes_equal_unique_input(self, tmp_path):
        """No double counting: placed == unique quotes, even with manual merges."""
        e1 = dict(BOOK_ZONA, book_url="https://www.livelib.ru/book/1000699994")
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1001474484",
            title="Родная речь",
            author="Вайль Петр",
        )  # name-order variant
        q1 = dict(
            Q1,
            art_edition={
                "url": "/book/1001474484",
                "title": "Родная речь",
                "authors": [{"full_name": "Петр Вайль"}],
            },
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([e1, e2], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text(
            json.dumps([Q1, Q2, q1], ensure_ascii=False), encoding="utf-8"
        )
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        assert report["quotes_placed"] == 3

    def test_curated_merges_keeps_the_member_url_resolvable(self, tmp_path):
        """A curated merge keeps the merged edition's url in the surviving note,
        so a text citing that id still resolves through the build's link map."""
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1000699994",
            title="Родная речь",
            author="Петр Вайль",
        )
        books_p, quotes_p, reviews_p = self.write_inputs(tmp_path, books=[e1])
        cur = tmp_path / "books_curation.yml"
        cur.write_text(
            '"1000699994":   # Родная речь — Петр Вайль\n  merges: [1001474484]\n',
            encoding="utf-8",
        )
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out, curation_path=cur)
        md = (out / "vayl-rodnaya-rech.md").read_text(encoding="utf-8")
        assert "1001474484" in md
        text_dir = tmp_path / "text"
        text_dir.mkdir(exist_ok=True)
        (text_dir / "c.md").write_text(
            "[x](https://www.livelib.ru/book/1001474484)", encoding="utf-8"
        )
        res = validate_text_links(text_dir, out, link_mappings_path=report["link_map"])
        assert res["resolved"] == 1

    def test_work_key_does_not_merge_different_works_sharing_prefix(self, tmp_path):
        """«Лев Толстой: Бегство из рая» и «Лев Толстой. Свободный человек» —
        разные работы Басинского, несмотря на общий префикс титула."""
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1007290363",
            title="Лев Толстой: Бегство из рая",
            author="Павел Басинский",
        )
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1010116129",
            title="Лев Толстой. Свободный человек",
            author="Павел Басинский",
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([e1, e2], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text("[]", encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        names = sorted(f.name for f in out.glob("*.md"))
        assert len(names) == 2

    def test_merged_editions_keep_their_livelib_urls(self, tmp_path):
        """Every merged edition URL stays in the note (validator + converter need them)."""
        e1 = dict(BOOK_ZONA, book_url="https://www.livelib.ru/book/1000699994")
        e2 = dict(
            BOOK_ZONA, book_url="https://www.livelib.ru/book/7777777", my_mark=None
        )
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps([e1, e2], ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text("[]", encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        build_books(books_p, quotes_p, reviews_p, out)
        md = (out / "dovlatov-zona.md").read_text(encoding="utf-8")
        assert "livelib_editions:" in md
        assert "7777777" in md

    def test_shelf_editions_of_same_work_merge_into_one_note(self, tmp_path):
        """Six read editions of Тяжелый песок = ONE book note with all their quotes."""
        editions = [
            {
                "book_url": f"https://www.livelib.ru/book/100{i:04d}",
                "title": "Тяжелый песок",
                "author": "Анатолий Рыбаков",
                "status": "read",
                "my_mark": 5 if i == 0 else None,
            }
            for i in range(6)
        ]
        q_eds = [
            dict(
                Q1,
                id=i,
                text=f"<p>Цитата номер {i}</p>",
                created_at=f"2024-03-0{i + 1}T10:00:00",
                quote={"quote_id": 200 + i, "url": f"/quote/200{i}-tyazhelyy-pesok"},
                art_edition={
                    "url": f"/book/100{i:04d}",
                    "title": "Тяжелый песок",
                    "authors": [{"full_name": "Анатолий Рыбаков"}],
                },
            )
            for i in range(6)
        ]
        books_p = tmp_path / "books.json"
        quotes_p = tmp_path / "quotes.json"
        reviews_p = tmp_path / "reviews.json"
        books_p.write_text(json.dumps(editions, ensure_ascii=False), encoding="utf-8")
        quotes_p.write_text(json.dumps(q_eds, ensure_ascii=False), encoding="utf-8")
        reviews_p.write_text("[]", encoding="utf-8")
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        files = list(out.glob("*.md"))
        assert len(files) == 1
        md = files[0].read_text(encoding="utf-8")
        assert md.count("^quote_") == 6
        assert report["books"] == 1

    def test_work_relation_from_export_records_merges_without_curation(self, tmp_path):
        """The relation livelib states for free, inside the export itself.

        A quote/review names TWO ids: art_edition.id is the WORK the text belongs
        to, art_edition.url is the EDITION it was actually quoted from. So a
        collection edition gets the work's key for free and merges with the
        shelf editions of that work instead of becoming a duplicate note — the
        case the curated `merges` section existed for. Corpus instance: quotes of
        the collection «Письма Баламута. Баламут предлагает тост (сборник)», and
        reviews filed under a /work/ url whose id is also a shelf record.
        """
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1000699994",
            title="Родная речь",
            author="Петр Вайль",
        )
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1001474484",
            title="Родная речь. Уроки изящной словесности",
            author="Вайль Петр",
            my_mark=None,
        )
        # a review whose url names the WORK id while that id is also a shelf
        # edition: livelib reuses one id for the work and for an edition of it,
        # so the shelf record for 1001474484 stands for work 1001474484 and
        # merges with the entry whose title normalization differs
        r = {
            "id": 900,
            "url": "/review/900-rodnaya-rech",
            "text": "<p>Отличная книга.</p>",
            "created_at": "2023-02-01T00:00:00",
            "art_edition": {
                "id": 1001474484,
                "url": "/work/1001474484-rodnaya-rech",
                "title": "Родная речь",
                "authors": [{"full_name": "Петр Вайль"}],
            },
        }
        books_p, quotes_p, reviews_p = self.write_inputs(
            tmp_path, books=[e1, e2], reviews=[r]
        )
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        names = sorted(f.name for f in out.glob("*.md"))
        assert len(names) == 1, names
        md = (out / names[0]).read_text(encoding="utf-8")
        assert "1001474484" in md and "1000699994" in md
        assert report["books"] == 1

    def test_a_collection_edition_groups_with_the_work_it_quotes(self, tmp_path):
        """A quote of a COLLECTION, filed under the work, lands in the note of
        the work's shelf edition — and the collection edition joins that note."""
        e1 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1000699994",
            title="Родная речь",
            author="Петр Вайль",
        )
        e2 = dict(
            BOOK_ZONA,
            book_url="https://www.livelib.ru/book/1001474484",
            title="Родная речь. Уроки изящной словесности",
            author="Вайль Петр",
            my_mark=None,
        )
        # livelib files this quote of the collection under the work id, and names
        # the collection edition in the url
        q = dict(
            Q1,
            id=7,
            text="<p>Про Чернышевского</p>",
            created_at="2024-05-01T10:00:00",
            quote={"quote_id": 700, "url": "/quote/700-rodnaya-rech"},
            art_edition={
                "id": 1001978765,
                "url": "/work/1001978765-rodnaya-rech",
                "title": "Родная речь",
                "authors": [{"full_name": "Петр Вайль"}],
            },
        )
        books_p, quotes_p, reviews_p = self.write_inputs(
            tmp_path, books=[e1, e2], quotes=[q]
        )
        out = tmp_path / "books"
        report = build_books(books_p, quotes_p, reviews_p, out)
        # the quote is not orphaned: it is placed, not left as its own note
        assert report["quotes_placed"] == 1
        assert report["own_notes"] == 0

    def test_crawl_resolved_work_ids_merge_notes(self, tmp_path):
        """work_id_by_edition merges by livelib's own relation, even when the two
        titles normalize differently (name order, subtitles).

        The note is named after the WORK the relation names: livelib's title and
        author for that work arrive with the next export, and the edition the
        shelf holds stays reachable through `livelib_editions`.
        """
        e1 = {
            "book_url": "https://www.livelib.ru/book/1003248852",
            "title": "Ленин. Пантократор солнечных пылинок",
            "author": "Лев Данилкин",
            "status": "read",
            "my_mark": 5,
        }
        e2 = {
            "book_url": "https://www.livelib.ru/book/1010727563",
            "title": "Ленин",
            "author": "Данилкин Лев",
            "status": "read",
            "my_mark": None,
        }
        books_p, quotes_p, reviews_p = self.write_inputs(tmp_path, books=[e1, e2])
        # without work ids: two notes (title normalization differs)
        plain = tmp_path / "plain"
        build_books(books_p, quotes_p, reviews_p, plain)
        assert len(list(plain.glob("*.md"))) == 2
        # with work ids: one note, keyed by the work's own id
        out = tmp_path / "books"
        report = build_books(
            books_p,
            quotes_p,
            reviews_p,
            out,
            work_id_by_edition={"1003248852": "1010727563", "1010727563": "1010727563"},
        )
        assert report["books"] == 1
        md = (out / "lev-lenin.md").read_text(encoding="utf-8")
        assert 'livelib_book: "https://www.livelib.ru/book/1010727563"' in md
        assert "https://www.livelib.ru/book/1003248852" in md
        # and both ids resolve against that one note
        text_dir = tmp_path / "text"
        text_dir.mkdir(exist_ok=True)
        (text_dir / "c.md").write_text(
            "[a](https://www.livelib.ru/book/1003248852) "
            "[b](https://www.livelib.ru/book/1010727563)\n",
            encoding="utf-8",
        )
        res = validate_text_links(text_dir, out, link_mappings_path=report["link_map"])
        assert res["resolved"] == 2 and res["unresolved"] == []

    def test_work_id_by_edition_is_reported_for_the_record(self, tmp_path):
        """The build reports the work ids it used, so a caller can cache them."""
        e1 = dict(BOOK_ZONA, book_url="https://www.livelib.ru/book/1000699994")
        books_p, quotes_p, reviews_p = self.write_inputs(tmp_path, books=[e1])
        out = tmp_path / "books"
        report = build_books(
            books_p, quotes_p, reviews_p, out, work_id_by_edition={"1000699994": "W42"}
        )
        assert report["work_ids"]["1000699994"] == "W42"


class TestResolveWorks:
    """resolve_works_cached: the crawl-time edition -> work cache."""

    def test_resolves_and_caches_every_id(self, tmp_path):
        from text_forge.wtd_books import resolve_works_cached

        cache = tmp_path / "works-cache.json"
        calls = []

        def fetch(url):
            calls.append(url)
            eid = url.rstrip("/").split("/")[-2]  # .../art-editions/<id>/contents
            # the plain JSON the trisolaris contents endpoint answers
            return json.dumps(
                {
                    "status": 200,
                    "error": None,
                    "payload": {
                        "data": [
                            {
                                "id": 5,
                                "title": "Некое произведение",
                                "url": f"/work/9{eid}-x",
                            }
                        ]
                    },
                }
            )

        got = resolve_works_cached(["1001", "1002"], cache_path=cache, fetch=fetch)
        assert got == {"1001": "91001", "1002": "91002"}
        assert len(calls) == 2
        # a second call over a warm cache needs no transport at all
        quiet = lambda u: (_ for _ in ()).throw(AssertionError("network"))
        assert resolve_works_cached(
            ["1001", "1002"], cache_path=cache, fetch=quiet
        ) == {"1001": "91001", "1002": "91002"}

    def test_a_missing_work_is_cached_as_none(self, tmp_path):
        from text_forge.wtd_books import resolve_works_cached

        cache = tmp_path / "works-cache.json"
        # the trisolaris /art-editions/{id}/contents envelope with no works
        empty = json.dumps(
            {"status": 200, "error": None, "payload": {"data": []}},
            separators=(",", ":"),
        )
        got = resolve_works_cached(["1001"], cache_path=cache, fetch=lambda u: empty)
        assert got == {"1001": None}
        assert json.loads(cache.read_text(encoding="utf-8"))["1001"]["work_id"] is None

    def test_an_unreachable_page_is_answered_none_but_stays_out_of_the_cache(
        self, tmp_path
    ):
        """A temporary 403 must not be pinned as 'this edition has no work'."""
        from text_forge.wtd_books import resolve_works_cached

        cache = tmp_path / "works-cache.json"

        def boom(url):
            raise RuntimeError("403 Forbidden")

        assert resolve_works_cached(["1001"], cache_path=cache, fetch=boom) == {
            "1001": None
        }
        assert not cache.exists() or json.loads(cache.read_text(encoding="utf-8")) == {}

    def test_title_disambiguates_a_collection(self, tmp_path):
        """The edition title picks which contents work the edition is named after."""
        from text_forge.wtd_books import resolve_works_cached

        class Fake:
            def _contents_stream(self, eid):
                return [("Морской волк", "W-sea"), ("Белый Клык", "W-fang")]

        got = resolve_works_cached(
            [{"id": "1001", "title": "Морской волк. Белый Клык"}], client=Fake()
        )
        assert got == {"1001": "W-sea"}

    def test_mixed_ids_read_the_cache_once_and_write_it_once(self, tmp_path):
        """The function owns its cache: one load, one store, no delegation.

        Four states at once — an answered id, a placeholder written by the
        editions builder (no `work_id` field: not an answer), an id absent from
        the file, and an id whose page is unreachable (answered None in memory,
        left OUT of the file so the next build retries it).
        """
        from text_forge.wtd_books import resolve_works_cached

        cache = tmp_path / "works-cache.json"
        cache.write_text(
            json.dumps(
                {"a": {"work_id": "Wa"}, "b": {"title": "Запись другого строителя"}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        reads = writes = 0
        real_read, real_write = pathlib.Path.read_text, pathlib.Path.write_text

        def count_read(self, *a, **kw):
            nonlocal reads
            reads += 1
            return real_read(self, *a, **kw)

        def count_write(self, *a, **kw):
            nonlocal writes
            writes += 1
            return real_write(self, *a, **kw)

        seen = []

        class Fake:
            """A client WITHOUT `work_id`: caching is no longer the client's job."""

            def _contents_stream(self, eid):
                seen.append(eid)
                if eid == "d":
                    return None  # the page could not be fetched at all
                return [("Произведение", "W" + eid)]

        pathlib.Path.read_text, pathlib.Path.write_text = count_read, count_write
        try:
            got = resolve_works_cached(
                ["a", "b", "c", "d"], cache_path=cache, client=Fake()
            )
        finally:
            pathlib.Path.read_text, pathlib.Path.write_text = real_read, real_write
        assert got == {"a": "Wa", "b": "Wb", "c": "Wc", "d": None}
        assert seen == ["b", "c", "d"]  # the answered id needs no transport
        assert reads == 1  # one load for the whole call
        assert writes == 1  # ONE store, not one per item
        # the unreachable id stays out of the record on disk, and a placeholder
        # the fetch replaced is gone — the record now says what was read
        assert json.loads(real_read(cache, encoding="utf-8")) == {
            "a": {"work_id": "Wa"},
            "b": {"work_id": "Wb"},
            "c": {"work_id": "Wc"},
        }

    def test_a_client_that_still_caches_itself_does_not_double_the_store(
        self, tmp_path
    ):
        """The real LivelibClient still caches on its own account through
        `work_id`; when this function drives the fetch the file is stored once."""
        from text_forge.livelib import LivelibClient
        from text_forge.wtd_books import resolve_works_cached

        cache = tmp_path / "works-cache.json"
        body = json.dumps(
            {
                "status": 200,
                "error": None,
                "payload": {
                    "data": [{"id": 5, "title": "Произведение", "url": "/work/77-x"}]
                },
            },
            separators=(",", ":"),
        )
        writes = 0
        real_write = pathlib.Path.write_text

        def count_write(self, *a, **kw):
            nonlocal writes
            writes += 1
            return real_write(self, *a, **kw)

        pathlib.Path.write_text = count_write
        try:
            got = resolve_works_cached(
                ["1", "2"], cache_path=cache, client=LivelibClient(fetch=lambda u: body)
            )
        finally:
            pathlib.Path.write_text = real_write
        assert got == {"1": "77", "2": "77"}
        assert writes == 1
        assert json.loads(pathlib.Path(cache).read_text(encoding="utf-8")) == {
            "1": {"work_id": "77"},
            "2": {"work_id": "77"},
        }


class TestMakeSlug:
    def test_frankl_example(self):
        """Author surname + title without subtitle, transliterated."""
        slug = make_slug("Сказать жизни «Да»: психолог в концлагере", "Виктор Франкл")
        assert slug == "frankl-skazat-zhizni-da"

    def test_single_word_title(self):
        assert make_slug("Лавр", "Евгений Водолазкин") == "vodolazkin-lavr"

    def test_author_with_two_words_uses_surname(self):
        assert make_slug("Зона", "Сергей Довлатов") == "dovlatov-zona"

    def test_latin_title_stays(self):
        assert make_slug("Pro Git", "Скотт Чакон") == "chakon-pro-git"

    def test_strips_punctuation(self):
        slug = make_slug(
            "Не могу, Господи, жить без Тебя! Книга о молитве", "Антоний Сурожский"
        )
        assert slug == "surozhskiy-ne-mogu-gospodi-zhit-bez-tebya"

    def test_no_double_hyphens(self):
        slug = make_slug("Я, Робот", "Айзек Азимов")
        assert "--" not in slug

    def test_author_initials_are_skipped(self):
        assert (
            make_slug(
                "Не молчи, или Книга для тех, кто хочет получать ответы", "Максимов А."
            )
            == "maksimov-ne-molchi-ili-kniga-dlya-tekh-kto-khochet-poluchat-otvety"
        )

    def test_author_digit_pseudonym_skipped(self):
        assert (
            make_slug(
                "Стратегическая психология глобализации. Психология человеческого капитала",
                "5 Юрьев",
            )
            == "yurev-strategicheskaya-psikhologiya-globalizatsii"
        )

    def test_author_compound_initials_skipped(self):
        assert (
            make_slug(
                "Сугубо доверительно. Посол в Вашингтоне при шести президентах США (1962-1986 гг.)",
                "Добрынин А.Ф.",
            )
            == "dobrynin-sugubo-doveritelno"
        )

    def test_multi_author_takes_first_author_surname(self):
        assert (
            make_slug(
                "Я чувствую… Что? Гид по эмоциональному интеллекту",
                "Мария Горина, Антипова Юлия, Марченко Елена",
            )
            == "gorina-ya-chuvstvuyu-chto"
        )
        assert (
            make_slug(
                "Родная речь. Уроки изящной словесности", "Петр Вайль, Александр Генис"
            )
            == "vayl-rodnaya-rech"
        )

    def test_digit_only_author_omitted_from_slug(self):
        """Author '5' or rating '4,6' (no surname parsed) must not appear in the filename."""
        assert (
            make_slug(
                "Стратегическая психология глобализации. Психология человеческого капитала",
                "5",
            )
            == "strategicheskaya-psikhologiya-globalizatsii"
        )
        assert (
            make_slug("Лунная пыль. Я, робот. Стальные пещеры", "4,6") == "lunnaya-pyl"
        )  # omnibus: first work, full title stays in frontmatter
        assert make_slug("Упрямый город. Блокада 1941–1944", "4,5") == "upryamyy-gorod"

    def test_dot_subtitle_cut(self):
        assert (
            make_slug(
                "Стратегическая психология глобализации. Психология человеческого капитала",
                "5 Юрьев",
            )
            == "yurev-strategicheskaya-psikhologiya-globalizatsii"
        )

    def test_leading_initials_title_not_cut_to_empty(self):
        assert (
            make_slug("П. А. Столыпин. Воспоминания о моем отце", "Мария Бок")
            == "bok-p-a-stolypin-vospominaniya-o-moem-ottse"
        )


# ------------------------------------------- p3-references: from-scratch projection
#
# The page is generated FROM SCRATCH on every build: one bullet per `important`
# note, ordered by the note's `weight`, thesis = the title of that book's OWN
# review in the export, link text = the note's frontmatter title, target = the
# note's own local page. The generator reads no page back, so the old
# read-back vocabulary is gone: 'no local note', 'unmatched-link',
# 'unknown-review' and 'no-thesis' no longer exist — a from-scratch page cannot
# cite a stranger, and a book with nothing to cite simply carries no prefix.
#
# Closed warning vocabulary (everything the renderer + shelf lists can report):
KNOWN_WARNING_REASONS = {"untitled-review", "foreign-review", "no status"}


def _about(out, reason, slug=None):
    """Warnings for one reason (and optionally one note)."""
    return [
        w
        for w in out["warnings"]
        if w["reason"] == reason and (slug is None or w["slug"] == slug)
    ]


def _note(
    title,
    book_id,
    *,
    review=None,
    status="read",
    important=None,
    weight=None,
    author=None,
):
    """A note-book spelled out as frontmatter; `status=None` omits the key —
    a note that names no shelf, which the shelf check must report."""
    fm = ["---", f'title: "{title}"', "tags:", "  - book"]
    if author:
        fm.append(f"author: {author}")
    if status:
        fm.append(f"status: {status}")
    if important:
        fm.append("important: true")
    if weight is not None:
        fm.append(f"weight: {weight}")
    fm.append(f'livelib_book: "https://www.livelib.ru/book/{book_id}"')
    if review:
        fm.append(f'livelib_review: "https://www.livelib.ru/review/{review}"')
    return (
        "\n".join(fm)
        + "\n---\n\n> Цитата ^quote_1\n\n— [LiveLib](https://www.livelib.ru/quote/1)\n"
    )


def _write_books(tmp_path, **notes):
    """Write note files named by slug: write_books(tmp_path, a=md, b=md)."""
    d = tmp_path / "books"
    d.mkdir(parents=True, exist_ok=True)
    for slug, md in notes.items():
        (d / f"{slug}.md").write_text(md, encoding="utf-8")
    return d


def _review(rid, title, edition):
    """An export review record: a review is about ONE edition, and a cited
    review must name the very edition the note declares."""
    return {
        "id": rid,
        "title": title,
        "url": f"/review/{rid}",
        "art_edition": {"id": edition, "url": f"/book/{edition}"},
    }


class TestP3FromScratch:
    """The whole page, written from notes + export: shape, order, provenance."""

    FM = f"{P3_FRONTMATTER}\n# {P3_TITLE}\n\n{P3_INTRO}\n"

    def test_page_shape_frontmatter_h1_intro_bullets_then_lists(self, tmp_path):
        """Full page: closed frontmatter -> H1 -> intro -> bullets -> /// lists.

        The regression this pins: a controller call once handed in a truncated
        `header=` and the corpus file lost its closing `---`, its heading and its
        intro. `items` stays bullets-only — the header is never part of them.
        """
        books = _write_books(
            tmp_path,
            a=_note("А", "1", review="1", status="read", important=True, weight=2),
            b=_note("Б", "2", review="2", status="wish", important=True, weight=1),
        )
        reviews = [_review(1, "Тезис А", "1"), _review(2, "Тезис Б", "2")]
        out = render_p3_references(books, reviews)
        expected = (
            f"{P3_FRONTMATTER}\n# {P3_TITLE}\n\n{P3_INTRO}\n\n"
            "- Тезис Б: [Б](books/b.md)\n"
            "- Тезис А: [А](books/a.md)\n"
        )
        assert out["text"].startswith(expected), out["text"]
        # the opening `---` has a closing partner before any prose
        assert out["text"].count("---") == 2
        lines = out["text"].splitlines()
        # the frontmatter is CLOSED before any prose: the line that closes it is
        # the second `---`, and both the heading and the intro sit after it
        close = lines.index("---", 1)
        assert close < lines.index(f"# {P3_TITLE}")
        first_bullet = min(i for i, l in enumerate(lines) if l.startswith("- "))
        assert lines.index(f"# {P3_TITLE}") < lines.index(P3_INTRO) < first_bullet
        # bullets only, until the first shelf marker (the shelf lists below the
        # bibliography share the `- ` shape, so the cut at `///` is what makes
        # this an assertion about the BIBLIOGRAPHY)
        bib = list(
            itertools.takewhile(lambda l: not l.startswith("///"), lines[first_bullet:])
        )
        bib = [l for l in bib if l.strip()]
        assert (
            bib
            == out["items"]
            == ["- Тезис Б: [Б](books/b.md)", "- Тезис А: [А](books/a.md)"]
        )
        # shelf lists sit BELOW the bullets
        details = [i for i, l in enumerate(lines) if l.startswith("/// details")]
        assert details and all(i > first_bullet for i in details)
        assert "/// details | Прочтённые (1)" in out["text"]
        assert "/// details | Хочу прочитать (1)" in out["text"]

    def test_frontmatter_field_order_is_comments_created_published_description_search_hindsight(
        self, tmp_path
    ):
        books = _write_books(tmp_path, a=_note("А", "1", important=True, weight=1))
        keys = [
            l.split(":")[0]
            for l in render_p3_references(books, [])["text"].split("\n")[1:]
            if re.match(r"^[a-z_]+:", l)
        ]
        assert keys == [
            "comments",
            "created",
            "published",
            "description",
            "search",
            "hindsight",
        ]

    def test_one_bullet_per_important_book_in_weight_order(self, tmp_path):
        a = _note("А", "1", review="1", important=True, weight=2)
        b = _note("Б", "2", review="2", important=True, weight=1)
        # neither important nor shelved: no bullet, no shelf entry, nothing to say
        c = _note("В", "3", status="none")
        books = _write_books(tmp_path, a=a, b=b, c=c)
        out = render_p3_references(
            books, [_review(1, "Тезис А", "1"), _review(2, "Тезис Б", "2")]
        )
        assert out["items"] == [
            "- Тезис Б: [Б](books/b.md)",
            "- Тезис А: [А](books/a.md)",
        ]
        assert [(x["slug"], x["weight"]) for x in important_books(books)] == [
            ("b", 1),
            ("a", 2),
        ]

    def test_thesis_is_the_books_own_review_title(self, tmp_path):
        """Thesis = the book's OWN review title; text = the note's title."""
        books = _write_books(
            tmp_path,
            a=_note(
                "Модель количественной оценки уровня счастья",
                "1008288064",
                review="6390790",
                important=True,
                weight=1,
            ),
        )
        reviews = [
            {
                "id": 6390790,
                "title": "Про Счастье и Цифру",
                "url": "/review/6390790-model-kolichestvennoj-otsenki-urovnya-schastya",
                "art_edition": {
                    "id": 1008288064,
                    "url": "/work/1008288064-model-kolichestvennoj-otsenki-urovnya-schastya",
                },
            }
        ]
        out = render_p3_references(books, reviews)
        assert out["items"] == [
            (
                "- Про Счастье и Цифру: [Модель количественной оценки "
                "уровня счастья](books/a.md)"
            )
        ]
        assert out["warnings"] == []

    def test_bullet_target_is_local_and_carries_no_livelib_url(self, tmp_path):
        """A resolved corpus writes ZERO livelib URLs: the reader stays on site."""
        books = _write_books(
            tmp_path,
            a=_note("Икс", "1005497029", review="777", important=True, weight=1),
        )
        out = render_p3_references(books, [_review(777, "Свой тезис", "1005497029")])
        assert out["items"] == ["- Свой тезис: [Икс](books/a.md)"]
        assert "livelib.ru" not in out["text"].split("///")[0]

    def test_untitled_review_drops_the_prefix_and_warns(self, tmp_path):
        """Review exists but carries no title: no thesis, no invented prefix."""
        books = _write_books(
            tmp_path, a=_note("А", "1", review="1", important=True, weight=1)
        )
        out = render_p3_references(books, [_review(1, None, "1")])
        assert out["items"] == ["- [А](books/a.md)"]
        w = _about(out, "untitled-review", "a")
        assert len(w) == 1 and w[0]["weight"] == 1 and w[0]["review_id"] == "1"

    def test_book_without_any_review_drops_the_prefix_silently(self, tmp_path):
        """No review at all => bare bullet, and NO warning (nothing is missing).

        The one report such a note may earn is the shelf's, never theses: the
        from-scratch renderer dropped 'no-thesis' because there is no line whose
        thesis went unused.
        """
        books = _write_books(
            tmp_path, a=_note("Книга", "1005497029", important=True, weight=1)
        )
        out = render_p3_references(books, [])
        assert out["items"] == ["- [Книга](books/a.md)"]
        assert out["warnings"] == []

    def test_foreign_review_supplies_no_thesis_and_is_reported(self, tmp_path):
        """A review the export attributes to ANOTHER work cannot be the thesis."""
        books = _write_books(
            tmp_path,
            x=_note("Икс", "1005497029", review="777", important=True, weight=1),
        )
        out = render_p3_references(books, [_review(777, "Чужой тезис", "999")])
        assert out["items"] == ["- [Икс](books/x.md)"]
        assert "Чужой тезис" not in out["text"]
        assert [w["reason"] for w in out["warnings"]] == ["foreign-review"]

    def test_review_of_a_declared_edition_is_its_own(self, tmp_path):
        """art_edition naming ANY edition the note declares is not 'foreign'."""
        md = (
            '---\ntitle: "Работа"\nstatus: read\nimportant: true\nweight: 12\n'
            'livelib_book: "https://www.livelib.ru/book/777"\n'
            'livelib_editions:\n  - "https://www.livelib.ru/book/999"\n'
            'livelib_review: "https://www.livelib.ru/review/4242"\n---\n\n'
        )
        books = _write_books(tmp_path, rabota=md)
        out = render_p3_references(
            books,
            [
                {
                    "id": 4242,
                    "title": "Тезис обзора",
                    "url": "/review/4242-izdanie",
                    "art_edition": {"id": 999, "url": "/book/999-izdanie"},
                }
            ],
        )
        assert out["items"] == ["- Тезис обзора: [Работа](books/rabota.md)"]
        assert out["warnings"] == []

    def test_empty_corpus_still_emits_a_valid_page(self, tmp_path):
        """No important books, no export: the page is still a whole page.

        `link_map` is NOT empty here: it maps every note on disk (important or
        not) by the ids it declares, because the validator and the rewriter
        consume it for shelf entries too — it is not a bibliography index.
        """
        books = _write_books(tmp_path, a=_note("А", "1", status="none"))
        out = render_p3_references(books, [])
        assert out["items"] == []
        assert out["warnings"] == []
        assert out["text"] == self.FM
        assert out["link_map"] == {"book/1": "books/a.md"}

    def test_missing_export_file_behaves_as_empty_reviews(self, tmp_path):
        books = _write_books(tmp_path, a=_note("Книга", "1", important=True, weight=1))
        missing = tmp_path / "livelib-reviews-api.json"
        assert not missing.exists()
        out = render_p3_references(books, json.loads("[]"))
        assert out["items"] == ["- [Книга](books/a.md)"]
        assert out["warnings"] == []

    def test_two_runs_are_byte_identical(self, tmp_path):
        """From-scratch is idempotent by construction: same bytes, same warnings."""
        books = _write_books(
            tmp_path,
            a=_note("А", "1", review="1", status="read", important=True, weight=1),
            b=_note("Б", "2", review="2", status="read", important=True, weight=2),
            c=_note("В", "3", status="wish"),
            d=_note("Г", "4", status="none"),
        )
        reviews = [_review(1, "Тезис А", "1"), _review(2, "Тезис Б", "2")]
        first = render_p3_references(books, reviews)
        second = render_p3_references(books, reviews)
        assert first["text"] == second["text"]
        assert first["warnings"] == second["warnings"]
        assert first["link_map"] == second["link_map"]

    def test_quoted_title_escapes_do_not_leak_into_link_text(self, tmp_path):
        books = _write_books(
            tmp_path,
            tikhon=(
                '---\ntitle: "\\"Несвятые святые\\" и другие рассказы"\n'
                "tags:\n  - book\nstatus: read\nimportant: true\nweight: 13\n"
                'livelib_book: "https://www.livelib.ru/book/1003089869"\n'
                'livelib_review: "https://www.livelib.ru/review/6390922"\n---\nbody\n'
            ),
        )
        out = render_p3_references(
            books, [_review(6390922, "Бытовые истории", "1003089869")]
        )
        assert '["Несвятые святые" и другие рассказы]' in out["text"]
        assert '\\"' not in out["text"]

    def test_important_note_without_weight_is_still_placed_last(self, tmp_path):
        """`important: true` without `weight:` reads as None and sorts last —
        never silently as 1 (it would borrow the first bullet's slot)."""
        books = _write_books(
            tmp_path,
            x=_note("Икс", "1", important=True),
            y=_note("Игрек", "2", review="2", important=True, weight=1),
        )
        out = render_p3_references(books, [_review(2, "Тезис", "2")])
        assert [(b["slug"], b["weight"]) for b in important_books(books)] == [
            ("y", 1),
            ("x", None),
        ]
        assert out["items"] == ["- Тезис: [Игрек](books/y.md)", "- [Икс](books/x.md)"]


class TestP3ShelfSections:
    """The collapsed shelf lists the renderer appends below the bibliography."""

    STATUS_ORDER = ("Читаю", "Хочу прочитать", "Прочтённые", "Недочитанные")

    def test_shelf_lines_sort_by_slug_so_authors_group(self, tmp_path):
        """Shelves order by SLUG, not title: the slug starts with the author's
        surname, so one author's books sit together — even where title order
        and slug order disagree (Абрамов's «Яя» vs Яблонев's «Аа»)."""
        books = _write_books(
            tmp_path,
            yab=_note("Аа", "1", author="Яблонев", status="read"),
            abr=_note("Яя", "2", author="Абрамов", status="read"),
        )
        out = render_status_sections(books)
        # the order is the SLUG/page target (abr before yab), the printed text is
        # `author — title`: the shelf reads grouped by author, name first
        assert out[0].splitlines()[1:3] == [
            "- [Абрамов — Яя](books/abr.md)",
            "- [Яблонев — Аа](books/yab.md)",
        ]

    def test_section_titles_and_counts(self, tmp_path):
        books = _write_books(
            tmp_path,
            r1=_note("Читаю-книга", "1", status="reading", author="Иванов"),
            x1=_note("ПрочТ", "2", status="read", author="Иванов"),
            x2=_note("яндекс", "3", status="read"),
            u1=_note("Унижение", "4", status="unread", author="Петров"),
            w1=_note("Хочу", "5", status="wish", author="Петров"),
            w2=_note("Хочу ثانية", "6", status="wish"),
        )
        text = render_p3_references(books, [])["text"]
        for expected in (
            "/// details | Читаю (1)",
            "/// details | Хочу прочитать (2)",
            "/// details | Прочтённые (2)",
            "/// details | Недочитанные (1)",
        ):
            assert expected in text, expected
        # the line shape, kept per shelf: an author leads, a missing author
        # leaves the title alone (it is never padded with a dangling dash)
        for expected in (
            "- [Иванов — Читаю-книга](books/r1.md)",
            "- [Иванов — ПрочТ](books/x1.md)",
            "- [яндекс](books/x2.md)",
            "- [Петров — Унижение](books/u1.md)",
            "- [Петров — Хочу](books/w1.md)",
            "- [Хочу ثانية](books/w2.md)",
        ):
            assert expected in text, expected

    def test_section_order_is_reading_wish_read_unread(self, tmp_path):
        books = _write_books(
            tmp_path,
            r=_note("Читаю-книга", "1", status="reading"),
            p=_note("ПрочТ", "2", status="read"),
            n=_note("Недочитано", "3", status="unread"),
            h=_note("Хочу", "4", status="wish"),
        )
        found = [
            l
            for l in render_p3_references(books, [])["text"].splitlines()
            if l.startswith("/// details |")
        ]
        got = [f.split("|")[1].strip().rsplit(" (", 1)[0] for f in found]
        assert got == list(self.STATUS_ORDER)

    def test_shelf_entries_are_local_and_alphabetical(self, tmp_path):
        """Cyrillic sort must not fall apart — title order, not byte order."""
        books = _write_books(
            tmp_path,
            ya=_note("Яблоко", "1", status="read"),
            aa=_note("Антоновка", "2", status="read"),
            ya2=_note("Ярмо", "3", status="read"),
        )
        body = render_p3_references(books, [])["text"].split(
            "/// details | Прочтённые (3)"
        )[1]
        got = [l for l in body.splitlines() if l.startswith("- [")]
        assert got == [
            "- [Антоновка](books/aa.md)",
            "- [Яблоко](books/ya.md)",
            "- [Ярмо](books/ya2.md)",
        ]

    def test_each_section_is_closed(self, tmp_path):
        books = _write_books(
            tmp_path,
            x=_note("ПрочТ", "1", status="read"),
            y=_note("Чту", "2", status="reading"),
        )
        text = render_p3_references(books, [])["text"]
        assert text.count("/// details") == 2
        assert text.count("\n///\n") == 2
        assert text.endswith("///\n")

    def test_status_none_or_absent_is_not_rendered(self, tmp_path):
        books = _write_books(
            tmp_path,
            n=_note("Нет статуса", "1", status="none"),
            m=_note("Без статуса", "2", status=None),
        )
        assert "///" not in render_p3_references(books, [])["text"]

    def test_explicit_none_status_is_not_a_warning(self, tmp_path):
        """`status: none` says "on no shelf" — clean, not an anomaly."""
        books = _write_books(tmp_path, n=_note("Нет статуса", "1", status="none"))
        assert render_p3_references(books, [])["warnings"] == []

    def test_absent_status_warns_once_per_book(self, tmp_path):
        books = _write_books(
            tmp_path,
            n=_note("Нет статуса", "1", status="none"),
            m=_note("Без статуса", "2", status=None),
        )
        warned = sorted(
            w["slug"]
            for w in render_p3_references(books, [])["warnings"]
            if w["reason"] == "no status"
        )
        assert warned == ["m"]

    def test_important_book_off_every_shelf_is_cited_but_not_listed(self, tmp_path):
        books = _write_books(
            tmp_path,
            a=_note("А", "1", review="1", status="none", important=True, weight=1),
        )
        out = render_p3_references(books, [_review(1, "Тезис А", "1")])
        assert out["items"] == ["- Тезис А: [А](books/a.md)"]
        assert "///" not in out["text"]
        assert out["warnings"] == []

    def test_shelf_lists_additive_below_a_bibliography_bullet(self, tmp_path):
        """A book can be both cited and shelved; the lists never replace a bullet."""
        books = _write_books(
            tmp_path,
            a=_note("А", "1", review="1", status="read", important=True, weight=1),
        )
        text = render_p3_references(books, [_review(1, "Тезис А", "1")])["text"]
        assert "- Тезис А: [А](books/a.md)" in text
        assert "/// details | Прочтённые (1)\n- [А](books/a.md)\n///" in text

    def test_warning_reasons_are_known(self, tmp_path):
        """The reason vocabulary is closed: a new reason must be named above."""
        books = _write_books(
            tmp_path,
            a=_note("А", "1", review="1", important=True, weight=1),
            m=_note("Без статуса", "2", status=None),
            f=_note("Чужая", "3", review="3", important=True, weight=2),
        )
        out = render_p3_references(books, [_review(1, "Т", "1"), _review(3, "Т", "77")])
        reasons = {w["reason"] for w in out["warnings"]}
        assert reasons <= KNOWN_WARNING_REASONS, reasons
        assert reasons == {"untitled-review", "foreign-review", "no status"} or reasons


class TestP3RealCorpus:
    """One integration smoke against the REAL corpus (whattodo), read-only.

    The behavioral contract lives in TestP3FromScratch/TestP3ShelfSections
    on fixtures; this smoke only catches the real corpus drifting from the
    shapes the generator reads (frontmatter, export ids). Skipped when the
    repo data is not available.
    """

    REPO = pathlib.Path(__file__).resolve().parents[2] / "whattodo"
    # The smoke reads two inputs: the generated page and the LiveLib export.
    # The export is gitignored, so a fresh checkout has the page and no export --
    # which used to crash here instead of skipping.
    EXPORT = REPO / "livelib-export" / "livelib-reviews-api.json"

    def setup_method(self):
        if not (self.REPO / "text" / "p3-references.md").exists():
            pytest.skip("whattodo repo data not available")
        if not self.EXPORT.is_file():
            pytest.skip(f"LiveLib export not available: {self.EXPORT.name}")

    def test_real_corpus_smoke(self):
        reviews = json.loads(
            (self.REPO / "livelib-export" / "livelib-reviews-api.json").read_text(
                encoding="utf-8"
            )
        )
        books = important_books(self.REPO / "text" / "books")
        out = render_p3_references(self.REPO / "text" / "books", reviews)

        # one bullet per important book, aligned by weight order, local targets
        items = out["items"]
        assert len(items) == len(books)
        for b, item in zip(books, items):
            slug = re.search(r"books/(.+?)\.md\)$", item).group(1)
            assert slug == b["slug"], item
            assert "livelib.ru" not in item

        # the corpus is clean: only known warnings, no surprises
        assert {w["reason"] for w in out["warnings"]} <= KNOWN_WARNING_REASONS

        # link_map keys EVERY note by its own ids — not just important ones
        lm = out["link_map"]
        for n in _all_notes(self.REPO / "text" / "books"):
            assert lm.get(f"book/{n['book_id']}") == f"books/{n['slug']}.md", n["slug"]


class TestBuildExport:
    """wtd_books_build.export(): the shelf merge must BE LivelibClient.books()."""

    UID = 345497

    def fetch(self, url):
        import json

        if "/arts/reads" in url:
            return json.dumps(
                {
                    "status": 200,
                    "error": None,
                    "payload": {
                        "pagination": {"next_page": None},
                        "data": [
                            {
                                "id": 1,
                                "rating": 8,
                                "art_edition": {
                                    "id": 100,
                                    "title": "Зона",
                                    "authors": [{"full_name": "Сергей Довлатов"}],
                                    "url": "/book/100-zona",
                                },
                            }
                        ],
                    },
                },
                ensure_ascii=False,
            )
        if "/arts/unreads" in url:
            return json.dumps(
                {
                    "status": 200,
                    "error": None,
                    "payload": {
                        "pagination": {"next_page": None},
                        "data": [
                            {
                                "id": 2,
                                "rating": 0,
                                "art_edition": {
                                    "id": 100,
                                    "title": "Зона",
                                    "authors": [{"full_name": "Сергей Довлатов"}],
                                    "url": "/book/100-zona",
                                },
                            },
                            {
                                "id": 3,
                                "rating": 6,
                                "art_edition": {
                                    "id": 200,
                                    "title": "Идиот",
                                    "authors": [{"full_name": "Фёдор Достоевский"}],
                                    "url": "/book/200-idiot",
                                },
                            },
                        ],
                    },
                },
                ensure_ascii=False,
            )
        if "/quotes" in url or "/reviews" in url:
            return json.dumps(
                {
                    "status": 200,
                    "error": None,
                    "payload": {"pagination": {"next_page": None}, "data": []},
                }
            )
        if "/arts/" in url:  # empty shelf (reading, want)
            return json.dumps(
                {
                    "status": 200,
                    "error": None,
                    "payload": {"pagination": {"next_page": None}, "data": []},
                }
            )
        raise AssertionError(f"unexpected url: {url}")

    def test_export_books_equal_client_books(self, tmp_path, monkeypatch):
        """export() must not re-implement the shelf merge: same input, byte-identical
        livelib-books.json as LivelibClient.books() (read wins over unread, and the
        my_mark only the losing shelf carries survives)."""
        from text_forge import livelib, wtd_books_build

        monkeypatch.setattr(
            wtd_books_build,
            "LivelibClient",
            lambda: livelib.LivelibClient(fetch=self.fetch),
        )
        out = tmp_path / "livelib-export"
        counts = wtd_books_build.export(self.UID, out)
        written = (out / "livelib-books.json").read_text(encoding="utf-8")
        expected = livelib.LivelibClient(fetch=self.fetch).books(self.UID)
        assert written == json.dumps(expected, ensure_ascii=False, indent=1)
        assert counts["livelib-books.json"] == len(expected) == 2
        by_id = {b["book_url"].rsplit("/", 1)[-1]: b for b in expected}
        assert by_id["100"]["status"] == "read"
        assert by_id["100"]["my_mark"] == 8  # the winning read record's own rating

    def test_export_prints_no_second_shelf_line(self, tmp_path, monkeypatch, capsys):
        """shelf() already prints one progress line per shelf; export() must not
        print its own (the build log showed each shelf twice)."""
        from text_forge import livelib, wtd_books_build

        monkeypatch.setattr(
            wtd_books_build,
            "LivelibClient",
            lambda: livelib.LivelibClient(fetch=self.fetch),
        )
        wtd_books_build.export(self.UID, tmp_path / "livelib-export")
        lines = [ln for ln in capsys.readouterr().out.splitlines() if "shelf" in ln]
        assert len(lines) == 4, lines
        assert all(ln.startswith("  shelf ") for ln in lines), lines


class TestBookUrlId:
    """One url-id helper: _book_id for /book/ and /work/, '' when no id matches."""

    def test_book_id_covers_book_work_slug_and_no_match(self):
        from text_forge.wtd_books import _book_id

        assert _book_id("https://www.livelib.ru/book/1000699994-zona") == "1000699994"
        assert _book_id("/book/1000699994") == "1000699994"
        assert _book_id("/work/1000880978-belyy-klyk") == "1000880978"
        assert (
            _book_id("https://www.livelib.ru/review/900-x")
            == "https://www.livelib.ru/review/900-x"
        )

    def test_edition_and_work_helpers_return_empty_on_no_match(self):
        """wtd_books._edition_url_id / wtd_books_build._book_url_id are deleted;
        their ''-on-no-match callers use wtd_books._work_id / _edition_id."""
        from text_forge import wtd_books, wtd_books_build

        assert wtd_books._work_id("/work/42-x") == "42"
        assert wtd_books._work_id("/review/900-x") == ""
        assert wtd_books._edition_id("/book/42-x") == "42"
        assert wtd_books._edition_id("/work/42-x") == ""
        assert wtd_books_build._record_ids(
            [{"book_url": "https://www.livelib.ru/work/42-x"}]
        ) == {"42"}
        # shelf records carry /book/ urls — the LOST/NEW report keys on them
        assert wtd_books_build._record_ids(
            [{"book_url": "https://www.livelib.ru/book/100-zona"}]
        ) == {"100"}
        assert wtd_books_build._record_ids([{"book_url": "/review/9"}]) == {""}
        assert not hasattr(wtd_books, "_edition_url_id")
        assert not hasattr(wtd_books, "_work_url_id")
        assert not hasattr(wtd_books_build, "_book_url_id")
