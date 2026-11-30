"""Shared Markdown attribution for book pages and the EPUB appendix."""

import re

_MARKUP = re.compile(r"[<>\[\]()`]")
_BOOK_URL = re.compile(
    r"https?://(?:www\.)?livelib\.ru/(?:book|work)/[0-9]+(?:-[\w-]+)?"
)


def _surname(author: str) -> str:
    """Last token that is neither an initial ('А.', 'А.Ф.') nor a digit ('5 Юрьев').

    Returns '' when no valid surname exists (digits-only author) — the slug then
    comes from the title alone.
    """
    for token in reversed(author.split()):
        if any(ch.isdigit() for ch in token):
            continue
        clean = token.strip(".")
        if len(clean) <= 1 or "." in token:
            continue
        return token
    return ""


def render_book_attribution(meta: dict) -> tuple[str, str]:
    """The author and source paragraphs, empty when its own field says nothing.

    Takes an ALREADY-PARSED frontmatter mapping: it parses nothing, imports no
    MkDocs, and knows no platform. A markup-bearing author renders no line —
    frontmatter text must not become HTML or markup on a reader's page.
    """
    author = meta.get("author")
    author_line = ""
    if isinstance(author, str):
        name = " ".join(author.split())
        if _surname(name) and not _MARKUP.search(name):
            author_line = f"Автор: {name}"

    url = meta.get("livelib_book")
    link_line = ""
    if isinstance(url, str):
        url = url.strip()
        if _BOOK_URL.fullmatch(url):
            # the stored value is verbatim: /work/ stays /work/, a slug tail stays
            link_line = f"Ссылка: [{url}]({url})"
    return author_line, link_line
