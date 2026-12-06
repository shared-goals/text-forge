"""Tests for `livelib_outside_books` — the post-rewrite cleanliness check.

After the rewrite pass, no chapter of text/*.md may still carry a livelib.ru
URL: those live only inside text/books/*.md (attribution + frontmatter). The
check reports every offender so `make books` fails loudly on a regression.
"""

import json
import pathlib
import re
import shutil

import pytest

from text_forge.wtd_books import livelib_outside_books, validate_text_links


def write_text(root, name, body):
    t = pathlib.Path(root) / "text"
    t.mkdir(parents=True, exist_ok=True)
    (t / name).write_text(body, encoding="utf-8")
    return t


def corpus_book_ids(export_dir, limit):
    """`limit` distinct livelib /book/ URLs, taken from the ids the corpus holds.

    Read from the export's shelf records (`livelib-books.json`) and kept to
    /book/ ids, the kind a chapter link may carry. Ids are taken in sorted order
    so the list is stable across runs, and the count fails loudly if the corpus
    ever shrinks below what the caller asks for.

    A shelf id names a note the build writes, so the only complaint the link
    check can raise about such a URL is that it sits OUTSIDE text/books/ — which
    is exactly what the test counts. (The curation file cannot be the source: it
    holds 55 entries, fewer than any caller here asks for.)
    """
    records = json.loads(
        (export_dir / "livelib-books.json").read_text(encoding="utf-8")
    )
    key = re.compile(r"https?://(?:www\.)?livelib\.ru/book/(\d+)")
    ids = sorted(
        {m.group(1) for r in records for m in [key.match(r.get("book_url") or "")] if m}
    )
    assert len(ids) >= limit, (len(ids), limit)
    return ids[:limit]


class TestLivelibOutsideBooks:
    def test_clean_text_reports_nothing(self, tmp_path):
        write_text(tmp_path, "ch.md", "[Книга](books/abe.md) и текст\n")
        assert livelib_outside_books(tmp_path) == []

    def test_chapter_link_is_reported(self, tmp_path):
        write_text(
            tmp_path, "ch.md", "[Книга](https://www.livelib.ru/book/1001616054)\n"
        )
        found = livelib_outside_books(tmp_path)
        assert len(found) == 1
        assert found[0]["url"] == "https://www.livelib.ru/book/1001616054"
        assert found[0]["file"] == "ch.md"
        assert found[0]["line"] == 1

    def test_every_kind_is_reported(self, tmp_path):
        write_text(
            tmp_path,
            "ch.md",
            "book https://www.livelib.ru/book/1 review "
            "https://www.livelib.ru/review/2 quote "
            "https://www.livelib.ru/quote/3 work "
            "https://www.livelib.ru/work/4\n",
        )
        assert len(livelib_outside_books(tmp_path)) == 4

    def test_http_and_www_variants_reported(self, tmp_path):
        write_text(
            tmp_path,
            "ch.md",
            "http://livelib.ru/book/1\nhttp://www.livelib.ru/review/2\n",
        )
        assert len(livelib_outside_books(tmp_path)) == 2

    def test_slugged_url_kept_in_full(self, tmp_path):
        write_text(
            tmp_path,
            "ch.md",
            "[К](https://www.livelib.ru/book/1001616054-chetvertyy-lednikovyy-period)\n",
        )
        found = livelib_outside_books(tmp_path)
        assert found[0]["url"].endswith("-chetvertyy-lednikovyy-period")

    def test_books_dir_is_excluded(self, tmp_path):
        write_text(tmp_path, "ch.md", "чисто\n")
        books = tmp_path / "text" / "books"
        books.mkdir(parents=True, exist_ok=True)
        (books / "abe.md").write_text(
            '---\nlivelib_book: "https://www.livelib.ru/book/1"\n---\n\n'
            "— [LiveLib](https://www.livelib.ru/quote/2)\n",
            encoding="utf-8",
        )
        assert livelib_outside_books(tmp_path) == []

    def test_curation_dir_is_excluded(self, tmp_path):
        write_text(tmp_path, "ch.md", "чисто\n")
        cur = tmp_path / "text" / "books" / "_curation"
        cur.mkdir(parents=True, exist_ok=True)
        (cur / "link-map.json").write_text(
            '{"https://www.livelib.ru/book/1": "abe"}', encoding="utf-8"
        )
        assert livelib_outside_books(tmp_path) == []

    def test_several_files_reported_with_paths(self, tmp_path):
        write_text(tmp_path, "a.md", "https://www.livelib.ru/book/1\n")
        write_text(tmp_path, "b.md", "text\nhttps://www.livelib.ru/review/2\n")
        found = livelib_outside_books(tmp_path)
        assert sorted(f["file"] for f in found) == ["a.md", "b.md"]

    def test_missing_text_dir_is_not_an_error(self, tmp_path):
        assert livelib_outside_books(tmp_path) == []

    def test_report_is_sorted_and_stable(self, tmp_path):
        write_text(
            tmp_path,
            "b.md",
            "https://www.livelib.ru/book/2 and https://www.livelib.ru/book/1\n",
        )
        write_text(tmp_path, "a.md", "https://www.livelib.ru/quote/3\n")
        found = livelib_outside_books(tmp_path)
        assert found == sorted(found, key=lambda f: (f["file"], f["line"]))


class TestLocalLinkForm:
    """The link check counts the canonical RELATIVE form (`books/<slug>.md`).

    A local target resolves when the note it names exists — the pair is written by
    this same pipeline, so a rebuild cannot break it in either spelling. What this
    class pins is that the new form is SEEN at all (a regex that stopped matching
    `books/<slug>.md` would silently drop hundreds of links from the total) and
    that a target naming no note is reported.
    """

    @staticmethod
    def note(book_id, slug):
        return (
            f'---\ntitle: "{slug}"\nstatus: read\n'
            f'livelib_book: "https://www.livelib.ru/book/{book_id}"\n---\n\n'
            "> Цитата ^quote_1\n\n— [LiveLib](https://www.livelib.ru/quote/9)\n"
        )

    @staticmethod
    def books(tmp_path, *slugs):
        d = tmp_path / "books"
        d.mkdir()
        for slug in slugs:
            (d / f"{slug}.md").write_text(
                TestLocalLinkForm.note("1", slug), encoding="utf-8"
            )
        return d

    def test_relative_link_resolves_by_slug(self, tmp_path):
        text_dir = write_text(tmp_path, "ch.md", "[Книга](books/abe.md)\n")
        books = self.books(tmp_path, "abe")
        res = validate_text_links(text_dir, books)
        assert res["total"] == 1
        assert res["resolved"] == 1
        assert res["unresolved"] == []

    def test_relative_form_resolves_through_the_mappings_file(self, tmp_path):
        """A note naming its subject by an id it does not print still resolves:
        the mapping's VALUE is the new relative target, verbatim."""
        text_dir = write_text(tmp_path, "ch.md", "[x](books/ghost.md)\n")
        books = tmp_path / "books"
        books.mkdir()
        res = validate_text_links(
            text_dir,
            books,
            link_mappings_path={"https://www.livelib.ru/book/5": "books/ghost.md"},
        )
        assert res["resolved"] == 1

    def test_relative_link_with_anchor_resolves(self, tmp_path):
        text_dir = write_text(tmp_path, "ch.md", "[ц](books/abe.md#quote_1)\n")
        books = self.books(tmp_path, "abe")
        res = validate_text_links(text_dir, books)
        assert res["resolved"] == 1
        assert res["unresolved"] == []

    def test_relative_link_to_missing_note_is_unresolved(self, tmp_path):
        """A relative target naming a note that is NOT on disk is a broken link.

        The pair a build writes always resolves (see the other tests in this
        class); what this pins is the failure a human must see: a chapter pointing
        at a slug no note owns — a renamed or deleted note.
        """
        text_dir = write_text(tmp_path, "ch.md", "[нет](books/ghost.md)\n")
        books = self.books(tmp_path, "abe")
        res = validate_text_links(text_dir, books)
        assert res["total"] == 1
        assert res["resolved"] == 0
        assert len(res["unresolved"]) == 1
        assert res["unresolved"][0]["url"] == "books/ghost.md"

    def test_local_link_to_a_note_is_resolved_whatever_its_form(self, tmp_path):
        """A local link whose note EXISTS resolves in both spellings, so no build
        is broken by the form it wrote — the form itself is pinned by the
        generator/rewriter tests, not here.
        """
        text_dir = write_text(
            tmp_path, "ch.md", "[новая](books/abe.md#quote_1) [старая](/books/abe/)\n"
        )
        books = self.books(tmp_path, "abe")
        res = validate_text_links(text_dir, books)
        assert res["total"] == 2
        assert res["resolved"] == 2
        assert res["unresolved"] == []


class TestValidationFlow:
    def test_validate_text_links_carries_the_new_key(self, tmp_path):
        text_dir = write_text(
            tmp_path, "ch.md", "[Книга](https://www.livelib.ru/book/1001616054)\n"
        )
        res = validate_text_links(text_dir, tmp_path / "books")
        assert "livelib_outside_books" in res
        assert len(res["livelib_outside_books"]) == 1

    def test_clean_text_dir_reports_empty(self, tmp_path):
        text_dir = write_text(tmp_path, "ch.md", "[Книга](books/abe.md)\n")
        res = validate_text_links(text_dir, tmp_path / "books")
        assert res["livelib_outside_books"] == []


class TestBuildReportsIt:
    """`make books` must PRINT the check — the report is only useful if a human
    sees it in the build log.

    Driven on a COPY of the real corpus (read-only source, tmp target): the
    build's own validator stage is checked against real book notes and a real
    export, with the network stage (export) stubbed out. `main()` deletes and
    rewrites text/books/, which is why the corpus is copied first — the real
    repo is never touched.
    """

    REPO = pathlib.Path(__file__).resolve().parents[2] / "whattodo"

    def setup_method(self):
        if not (self.REPO / "livelib-export" / "livelib-books.json").exists():
            pytest.skip("whattodo corpus data not available")

    def corpus_copy(self, tmp_path, chapter_body):
        root = tmp_path / "repo"
        shutil.copytree(self.REPO / "livelib-export", root / "livelib-export")
        shutil.copytree(self.REPO / "text", root / "text")
        # .cache is not copied: it holds only build output from previous runs, and
        # a run creates its own. The copy starts without it, so the link map the
        # tests read is one this run wrote.
        (root / "text" / "chapter.md").write_text(chapter_body, encoding="utf-8")
        # the corpus carries its curation as <root>/books_curation.yml, so the
        # fixture copies that file as it stands — no migration step. Without it
        # the curated ids would lose their note links and this class would be
        # measuring link loss it invented instead of reporting real ones.
        real = self.REPO / "books_curation.yml"
        if not real.exists():
            pytest.skip(f"corpus curation file not available: {real}")
        shutil.copy2(real, root / "books_curation.yml")
        return root

    def run_main(self, root, monkeypatch, capsys):
        from text_forge import livelib, wtd_books_build

        # the export stage is the network half: stub it, keep everything after
        monkeypatch.setattr(wtd_books_build, "export", lambda uid, out: {"stubbed": 0})
        monkeypatch.setattr(
            wtd_books_build,
            "LivelibClient",
            lambda: livelib.LivelibClient(fetch=lambda url: ""),
        )
        code = wtd_books_build.main(str(root))
        return code, capsys.readouterr().out

    def test_outside_links_are_printed(self, tmp_path, monkeypatch, capsys):
        root = self.corpus_copy(
            tmp_path, "[Книга](https://www.livelib.ru/book/1001616054)\n"
        )
        code, out = self.run_main(root, monkeypatch, capsys)
        assert "outside-books livelib links:" in out, out
        assert "OUTSIDE BOOKS:" in out and "chapter.md:1" in out, out
        # reported, not fatal: the rewrite is a separate, opt-in step
        assert code == 0, out

    def test_chapters_full_of_livelib_links_are_counted(
        self, tmp_path, monkeypatch, capsys
    ):
        """A chapter full of outside links: the build prints exactly what it finds.

        The real corpus no longer IS that corpus — its chapters were rewritten to
        local `books/*.md` pages, and the generator's bibliography carries no livelib
        URL either (a rebuild writes the last one away) — so a `>= 200` against
        whatever the corpus happens to hold today would assert a fact the corpus
        no longer has. The links are injected instead, which lets the count be
        pinned EXACTLY instead of floored: 240 distinct livelib URLs, chosen from
        ids the note-books declare (so `links:` stays clean and does not fail the
        build), all of them must come back as outside links — no double count, no
        miss. The p3 page the build regenerates adds nothing: with the local
        targets written back, the corpus contributes zero outside links.
        """
        ids = corpus_book_ids(self.REPO / "livelib-export", 240)
        body = "".join(f"См. https://www.livelib.ru/book/{i}\n" for i in ids)
        root = self.corpus_copy(tmp_path, body)
        code, out = self.run_main(root, monkeypatch, capsys)
        printed = [
            l for l in out.splitlines() if l.startswith("outside-books livelib links:")
        ]
        assert len(printed) == 1, out
        n = int(printed[0].rsplit(":", 1)[1])
        # the count is the injected set exactly: nothing counted twice, nothing missed
        assert n == len(ids), (n, len(ids), out)
        # and the per-link report names exactly the injected set, once each
        # (the print is `  OUTSIDE BOOKS: <url> (<file>:<line>)`)
        prefix = "  OUTSIDE BOOKS: "
        reported = [
            l[len(prefix) :].split(" (")[0]
            for l in out.splitlines()
            if l.startswith(prefix)
        ]
        assert len(reported) == len(ids), (len(reported), len(ids))
        assert set(reported) == {f"https://www.livelib.ru/book/{i}" for i in ids}
        assert code == 0, out
