'''
    Where chapters come from. A Source turns a chapter number into a url and knows how to parse that
    site's pages. New site types only need a subclass registered with @register_source("<type>").
'''
import re
from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Type

from .config import BookConfig
from .fetcher import Fetcher
from .parsing import PageParser

SOURCE_TYPES: Dict[str, Type["Source"]] = {}


def register_source(type_name: str):
    def decorator(cls):
        SOURCE_TYPES[type_name] = cls
        return cls
    return decorator


class Source(ABC):
    def __init__(self, name: str, parser: PageParser):
        self.name = name
        self.parser = parser

    @classmethod
    @abstractmethod
    def from_config(cls, config: dict, parser: PageParser) -> "Source":
        '''parser is the one built from config["parser"], or inherited from the parent source'''

    def prepare(self, chapters: List[int], fetcher: Fetcher) -> None:
        '''One time setup in the main process before downloading (e.g. loading an index page)'''

    @abstractmethod
    def url_for(self, chapter: int) -> Optional[str]:
        '''None when this source does not have the chapter'''

    def unavailable_reason(self, chapter: int) -> str:
        return f"{self.name}: no url for chapter {chapter}"


@register_source("template")
class TemplateSource(Source):
    '''Urls follow a pattern, e.g. https://site/book/chapter-{n}.html'''

    def __init__(self, name: str, parser: PageParser, url_template: str):
        super().__init__(name, parser)
        self.url_template = url_template

    @classmethod
    def from_config(cls, config, parser):
        return cls(config.get("name", "template"), parser, config["url_template"])

    def url_for(self, chapter):
        return self.url_template.format(n=chapter)


@register_source("catalog")
class CatalogSource(Source):
    '''
    Urls contain ids that cannot be guessed, so they are read from a catalog page that links every
    chapter. link_pattern is a regex with one group capturing the chapter number from the href.
    '''

    def __init__(self, name, parser, catalog_url, link_selector, link_pattern, base_url=""):
        super().__init__(name, parser)
        self.catalog_url = catalog_url
        self.link_selector = link_selector
        self.link_pattern = re.compile(link_pattern)
        self.base_url = base_url
        self.urls: Dict[int, str] = {}
        self.error: Optional[str] = None

    @classmethod
    def from_config(cls, config, parser):
        return cls(config.get("name", "catalog"), parser, config["catalog_url"], config["link_selector"],
                   config["link_pattern"], config.get("base_url", ""))

    def prepare(self, chapters, fetcher):
        from bs4 import BeautifulSoup
        result = fetcher.fetch(self.catalog_url)
        if not result.ok:
            self.error = f"could not load {self.name} catalog: {result.error}"
            return
        soup = BeautifulSoup(result.value, features="html.parser")
        for link in soup.select(self.link_selector):
            match = self.link_pattern.search(link.get("href", ""))
            if match:
                self.urls[int(match.group(1))] = self.base_url + link["href"]

    def url_for(self, chapter):
        return self.urls.get(chapter)

    def unavailable_reason(self, chapter):
        return self.error or f"{self.name}: chapter {chapter} not listed in catalog"


def build_source(config: dict, inherited_parser: Optional[PageParser] = None) -> Source:
    parser = PageParser.from_config(config["parser"]) if "parser" in config else inherited_parser
    if parser is None:
        raise ValueError(f"source '{config.get('name', config['type'])}' has no parser")
    try:
        source_cls = SOURCE_TYPES[config["type"]]
    except KeyError:
        raise ValueError(f"unknown source type '{config['type']}', expected one of {sorted(SOURCE_TYPES)}")
    return source_cls.from_config(config, parser)


def _build_chain(config: dict, inherited_parser: Optional[PageParser] = None) -> List[Source]:
    '''A source followed by its fallbacks, which are tried in order when the chapter 404s'''
    primary = build_source(config, inherited_parser)
    return [primary] + [build_source(fallback, primary.parser) for fallback in config.get("fallbacks", [])]


class ChapterPlan:
    '''Which sources (in priority order) to try for each chapter'''

    def __init__(self, default_chain: List[Source], overrides: Dict[int, List[Source]]):
        self.default_chain = default_chain
        self.overrides = overrides

    @classmethod
    def from_config(cls, book: BookConfig) -> "ChapterPlan":
        overrides = {}
        for override in book.overrides:
            chain = _build_chain(override["source"])    # shared by every chapter listed in this override
            for chapter in override["chapters"]:
                overrides[chapter] = chain
        return cls(_build_chain(book.source), overrides)

    def candidates(self, chapter: int) -> List[Source]:
        return self.overrides.get(chapter, self.default_chain)

    def prepare(self, chapters: List[int], fetcher: Fetcher) -> None:
        '''Lets each source prepare once, for only the chapters that will use it'''
        wanted: Dict[int, List[int]] = {}
        sources: Dict[int, Source] = {}
        for chapter in chapters:
            for source in self.candidates(chapter):
                sources[id(source)] = source
                wanted.setdefault(id(source), []).append(chapter)
        for key, source in sources.items():
            source.prepare(wanted[key], fetcher)
