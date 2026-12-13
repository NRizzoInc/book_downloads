'''On-disk per-chapter html cache. A chapter that exists here is never downloaded again.'''
from html import escape
from pathlib import Path
from typing import Iterable, List

from .parsing import ParsedChapter


class ChapterStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def path(self, chapter: int) -> Path:
        return self.directory / f"chapter-{chapter:05d}.html"

    def exists(self, chapter: int) -> bool:
        return self.path(chapter).exists()

    def write(self, chapter: int, parsed: ParsedChapter) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        title = escape(parsed.title)
        self.path(chapter).write_text(
            f"<html><head><title>{title}</title></head><body><h1>{title}</h1>{parsed.content_html}</body></html>",
            encoding="utf-8")

    def paths(self, chapters: Iterable[int]) -> List[Path]:
        return [self.path(chapter) for chapter in chapters]
