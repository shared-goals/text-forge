from mkdocs.commands.build import build
from mkdocs.config import load_config


def test_book_metadata_is_rendered_from_frontmatter_only(tmp_path):
    docs = tmp_path / "docs"
    books = docs / "books"
    books.mkdir(parents=True)
    config_path = tmp_path / "mkdocs.yml"
    config_path.write_text(
        "site_name: Test\nplugins:\n  - text-forge:\n      auto_configure_theme: false\n"
        "markdown_extensions: [attr_list]\n",
        encoding="utf-8",
    )
    metadata = "---\nmy_mark: 10\nstatus: read\n---\n\n"
    body = "### 1 ^quote_1\n\n> Цитата\n"
    rated = books / "rated.md"
    rated.write_text(metadata + body, encoding="utf-8")
    # the frontmatter that names a reader's attribution: the name and the page
    # the note was taken from, beside the site-only status/mark fields
    (books / "attributed.md").write_text(
        '---\ntitle: "Тяжёлый песок"\nauthor: Анатолий Рыбаков\n'
        'livelib_book: "https://www.livelib.ru/book/1000443129"\n'
        "status: read\nmy_mark: 8\n---\n\nТекст страницы.\n",
        encoding="utf-8",
    )
    # a /work/ url is a WORK, not an edition: the reader must land on the work
    # the note names, so the stored path segment has to reach the HTML as is
    (books / "work.md").write_text(
        "---\nauthor: Виктор Франкл\n"
        'livelib_book: "https://www.livelib.ru/work/1007148466-skazhi-zhizni-da"\n'
        "---\n\nТекст страницы.\n",
        encoding="utf-8",
    )
    # nothing usable to attribute: a rating is no name, an id-less url no page
    (books / "blank.md").write_text(
        '---\nauthor: "4,6"\nlivelib_book: "no-id-here"\n---\n\nТекст.\n',
        encoding="utf-8",
    )
    (books / "unrated.md").write_text(
        "---\nstatus: wish\n---\n\nText.\n", encoding="utf-8"
    )
    (books / "unshelved.md").write_text(
        "---\nmy_mark: 7\nstatus: none\n---\n\nText.\n", encoding="utf-8"
    )
    (docs / "index.md").write_text(metadata + "Chapter.\n", encoding="utf-8")

    build(load_config(config_file=str(config_path)))

    def html(path):
        return (tmp_path / "site" / path / "index.html").read_text(encoding="utf-8")

    assert html("books/rated").count("<p>Полка: Прочтённые</p>") == 1
    assert html("books/rated").count("<p>Оценка: 10/10</p>") == 1
    assert 'id="quote_1"' in html("books/rated")
    assert rated.read_text(encoding="utf-8") == metadata + body
    assert "<p>Полка: Хочу прочитать</p>" in html("books/unrated")
    assert "Оценка:" not in html("books/unrated")
    assert "<p>Оценка: 7/10</p>" in html("books/unshelved")
    assert "Полка:" not in html("books/unshelved")
    assert "Оценка:" not in html("")
    assert "Полка:" not in html("")


def test_book_attribution_paragraphs_come_from_page_meta(tmp_path):
    """`Автор:` / `Ссылка:` above the content, with the site-only lines.

    The same words the EPUB appendix puts under the book heading (the function
    is shared — see tests/test_book_attribution.py); the site keeps shelf and
    mark as its own extra. Order: author, shelf, mark, link. Each line still
    omits itself when its own field is unusable, and the stored url — a /work/
    one — reaches the reader unchanged.
    """
    docs = tmp_path / "docs"
    books = docs / "books"
    books.mkdir(parents=True)
    config_path = tmp_path / "mkdocs.yml"
    config_path.write_text(
        "site_name: Test\nplugins:\n  - text-forge:\n      auto_configure_theme: false\n"
        "markdown_extensions: [attr_list]\n",
        encoding="utf-8",
    )
    (books / "attributed.md").write_text(
        '---\ntitle: "Тяжёлый песок"\nauthor: Анатолий Рыбаков\n'
        'livelib_book: "https://www.livelib.ru/book/1000443129"\n'
        "status: read\nmy_mark: 8\n---\n\nТекст.\n",
        encoding="utf-8",
    )
    (books / "author-only.md").write_text(
        "---\nauthor: Петр Вайль, Александр Генис\n---\n\nТекст.\n",
        encoding="utf-8",
    )
    (books / "link-only.md").write_text(
        '---\nlivelib_book: "https://www.livelib.ru/book/1003047920"\n---\n\nТекст.\n',
        encoding="utf-8",
    )
    (books / "work.md").write_text(
        "---\nauthor: Виктор Франкл\n"
        'livelib_book: "https://www.livelib.ru/work/1007148466-skazhi-zhizni-da"\n'
        "---\n\nТекст.\n",
        encoding="utf-8",
    )
    (books / "blank.md").write_text(
        '---\ntitle: Без имени\nauthor: "4,6"\nlivelib_book: "no-id-here"\n'
        "---\n\nТекст.\n",
        encoding="utf-8",
    )
    # the guard did not move: the same frontmatter on a NON-book page stays
    # invisible
    (docs / "index.md").write_text(
        "---\nauthor: Анатолий Рыбаков\n"
        'livelib_book: "https://www.livelib.ru/book/1000443129"\n---\n\nChapter.\n',
        encoding="utf-8",
    )

    build(load_config(config_file=str(config_path)))

    def html(path):
        return (tmp_path / "site" / path / "index.html").read_text(encoding="utf-8")

    full = html("books/attributed")
    # each line exactly once
    assert full.count("<p>Автор: Анатолий Рыбаков</p>") == 1
    assert full.count('<p>Ссылка: <a href="https://www.livelib.ru/book/1000443129">')
    assert "<p>Полка: Прочтённые</p>" in full
    assert "<p>Оценка: 8/10</p>" in full
    # the page's own content is what follows the block
    assert "<p>Текст.</p>" in full
    # reading order: the attribution author line, then the site's own shelf and
    # mark, then the source link. The Material template puts
    # the frontmatter title in <head> and in the menu before the body text, so
    # the order is checked from the first attribution paragraph onwards.
    body = full[full.index("<p>Автор: Анатолий Рыбаков</p>") :]
    marks = [
        ("<p>Автор: Анатолий Рыбаков</p>", "attribution author"),
        ("<p>Полка: Прочтённые</p>", "shelf"),
        ("<p>Оценка: 8/10</p>", "mark"),
        ('<p>Ссылка: <a href="https://www.livelib.ru/book/1000443129">', "source link"),
        ("<p>Текст.</p>", "content"),
    ]
    positions = [body.index(text) for text, _ in marks]
    assert positions == sorted(positions), [
        f"{name} at {pos}" for pos, (_, name) in zip(positions, marks)
    ]
    # the link text IS the url: a reader sees what the reader clicks
    assert (
        '<a href="https://www.livelib.ru/book/1000443129">'
        "https://www.livelib.ru/book/1000443129</a>"
    ) in full
    # the source file on disk keeps its bytes — this is a rendering, not a write
    assert "Ссылка:" not in (books / "attributed.md").read_text(encoding="utf-8")

    # one field unusable: only its own line goes, the other stays
    author_only = html("books/author-only")
    assert "<p>Автор: Петр Вайль, Александр Генис</p>" in author_only
    assert "Ссылка:" not in author_only
    assert "Полка:" not in author_only
    link_only = html("books/link-only")
    assert (
        '<a href="https://www.livelib.ru/book/1003047920">'
        "https://www.livelib.ru/book/1003047920</a>"
    ) in link_only
    assert "Автор:" not in link_only

    # a /work/ url is stored as a work, and stays one: no /book/ is invented
    work = html("books/work")
    url = "https://www.livelib.ru/work/1007148466-skazhi-zhizni-da"
    assert f'<p>Ссылка: <a href="{url}">{url}</a></p>' in work
    assert "/book/" not in work

    # nothing usable: no paragraphs at all
    blank = html("books/blank")
    assert "Автор:" not in blank
    assert "Ссылка:" not in blank

    # a chapter page carrying the same frontmatter gets nothing: the books/
    # guard is what this sits behind
    index = html("")
    assert "Автор:" not in index
    assert "Ссылка:" not in index
