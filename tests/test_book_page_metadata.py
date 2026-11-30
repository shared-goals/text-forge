from mkdocs.commands.build import build
from mkdocs.config import load_config


def test_book_metadata_is_rendered_from_frontmatter_only(tmp_path):
    docs = tmp_path / "docs"
    books = docs / "books"
    books.mkdir(parents=True)
    config_path = tmp_path / "mkdocs.yml"
    config_path.write_text(
        'site_name: Test\nplugins:\n  - text-forge:\n      auto_configure_theme: false\n'
        'markdown_extensions: [attr_list]\n',
        encoding="utf-8",
    )
    metadata = "---\nmy_mark: 10\nstatus: read\n---\n\n"
    body = "### 1 ^quote_1\n\n> Цитата\n"
    rated = books / "rated.md"
    rated.write_text(metadata + body, encoding="utf-8")
    (books / "unrated.md").write_text("---\nstatus: wish\n---\n\nText.\n", encoding="utf-8")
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
