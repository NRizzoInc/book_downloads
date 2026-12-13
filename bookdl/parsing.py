'''Turns a chapter page into (title, content html) using css selectors from the book config'''
from dataclasses import dataclass, field
from html import escape
from typing import List, Optional

from bs4 import BeautifulSoup


@dataclass(frozen=True)
class ParsedChapter:
    title: str
    content_html: str


@dataclass(frozen=True)
class PageParser:
    content_selector: str
    title_selector: Optional[str] = None        # falls back to "Chapter <n>"
    paragraph_selector: Optional[str] = None    # rebuilds the content from just these elements' text
    remove_selectors: List[str] = field(default_factory=list)

    @classmethod
    def from_config(cls, config: dict) -> "PageParser":
        return cls(**config)

    def parse(self, html, chapter: int) -> ParsedChapter:
        soup = BeautifulSoup(html, features="html.parser")
        content = soup.select_one(self.content_selector)
        if content is None:
            raise ValueError(f"'{self.content_selector}' not found")
        for tag in content.select(", ".join(["script", "style", *self.remove_selectors])):
            tag.extract()

        title_tag = soup.select_one(self.title_selector) if self.title_selector else None
        title = title_tag.get_text(strip=True) if title_tag else f"Chapter {chapter}"

        if self.paragraph_selector:
            paragraphs = [p.get_text(strip=True) for p in content.select(self.paragraph_selector)]
            if not paragraphs:
                raise ValueError(f"no '{self.paragraph_selector}' paragraphs found (locked or layout changed?)")
            return ParsedChapter(title, "".join(f"<p>{escape(p)}</p>" for p in paragraphs))
        return ParsedChapter(title, content.decode_contents())
