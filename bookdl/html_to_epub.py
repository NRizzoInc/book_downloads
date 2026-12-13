'''
    Combines a set of html files (one per chapter) into a single epub.

    Use from another script:
        from bookdl.html_to_epub import html_files_to_epub
        html_files_to_epub(chapter_paths, "out.epub", title="My Book", author="Me")

    Or from the command line (run from the repo root):
        python -m bookdl.html_to_epub out.epub --title "My Book" --author "Me" chapters/*.html
'''
import argparse
import os
import re
import uuid
from html import escape
from typing import Iterable, Optional, Sequence, Union

from bs4 import BeautifulSoup
from ebooklib import epub
from tqdm import tqdm

PathLike = Union[str, "os.PathLike[str]"]


def natural_sort_key(path: PathLike):
    '''Sort key so that chapter-2.html comes before chapter-10.html'''
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", os.path.basename(os.fspath(path)))]


def _chapter_from_html(html: str, fallback_title: str, content_selector: Optional[str]):
    '''Returns (title, body_html) for one html document'''
    soup = BeautifulSoup(html, features="lxml")
    for tag in soup(["script", "style"]):
        tag.extract()

    if content_selector:
        content = soup.select_one(content_selector)
        if content is None:
            raise ValueError(f"selector '{content_selector}' matched nothing")
    else:
        content = soup.body or soup

    heading = soup.find(["h1", "h2", "h3"])
    if heading and heading.get_text(strip=True):
        title = heading.get_text(strip=True)
    elif soup.title and soup.title.get_text(strip=True):
        title = soup.title.get_text(strip=True)
    else:
        title = fallback_title

    body_html = content.decode_contents()
    first_tag = next((child for child in content.children if getattr(child, "name", None)), None)
    starts_with_heading = first_tag is not None and first_tag.name in ("h1", "h2", "h3")
    # ebooklib requires non-empty content
    return title, body_html if body_html.strip() else "<p></p>", starts_with_heading


def html_files_to_epub(
    html_files: Iterable[PathLike],
    output_path: PathLike,
    title: str,
    author: str = "Unknown",
    language: str = "en",
    content_selector: Optional[str] = None,
    encoding: str = "utf-8",
    show_progress: bool = False,
) -> str:
    '''
    Builds one epub from html files, one chapter per file, in the order given.

    html_files: paths to the chapter html files (order is preserved)
    output_path: where to write the .epub (parent dirs are created)
    content_selector: optional css selector (e.g. "#chapter-content") limiting
        each file to the matching element. Defaults to the whole <body>.
    show_progress: show a tqdm progress bar while the chapters are processed
    Chapter titles come from the first h1-h3, then <title>, then the file name.
    Returns the path of the written epub.
    '''
    html_files = [os.fspath(f) for f in html_files]
    if not html_files:
        raise ValueError("no html files given")

    book = epub.EpubBook()
    book.set_identifier(str(uuid.uuid4()))
    book.set_title(title)
    book.set_language(language)
    book.add_author(author)

    chapters = []
    for index, path in enumerate(tqdm(html_files, desc="Building EPUB", unit="ch", disable=not show_progress), start=1):
        with open(path, "r", encoding=encoding) as html_file:
            html = html_file.read()
        fallback_title = os.path.splitext(os.path.basename(path))[0]
        try:
            chapter_title, body_html, starts_with_heading = _chapter_from_html(html, fallback_title, content_selector)
        except ValueError as err:
            raise ValueError(f"{path}: {err}") from err

        chapter = epub.EpubHtml(
            title=chapter_title,
            file_name=f"chapter_{index:05d}.xhtml",
            lang=language,
        )
        chapter.content = body_html if starts_with_heading else f"<h1>{escape(chapter_title)}</h1>{body_html}"
        book.add_item(chapter)
        chapters.append(chapter)

    book.toc = chapters
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", *chapters]

    output_path = os.fspath(output_path)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    if show_progress:
        print(f"Writing {output_path} ...")
    epub.write_epub(output_path, book)
    return output_path


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Combine html files into a single epub")
    parser.add_argument("output", help="path of the epub to create")
    parser.add_argument("html_files", nargs="+", help="chapter html files; naturally sorted unless --keep-order")
    parser.add_argument("--title", required=True)
    parser.add_argument("--author", default="Unknown")
    parser.add_argument("--language", default="en")
    parser.add_argument("--selector", help='css selector of the chapter content, e.g. "#chapter-content"')
    parser.add_argument("--keep-order", action="store_true", help="use the files in the order given")
    args = parser.parse_args(argv)

    files = args.html_files if args.keep_order else sorted(args.html_files, key=natural_sort_key)
    out = html_files_to_epub(files, args.output, args.title, args.author, args.language, args.selector)
    print(f"Wrote {len(files)} chapters to {out}")


if __name__ == "__main__":
    main()
