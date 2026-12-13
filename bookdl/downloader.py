'''Downloads one chapter by walking its source chain; never raises'''
from dataclasses import dataclass
from typing import Optional, Protocol

from .fetcher import Fetcher
from .sources import ChapterPlan
from .store import ChapterStore


class Reporter(Protocol):
    def started(self, chapter: int) -> None: ...
    def log(self, message: str) -> None: ...


@dataclass
class ChapterResult:
    chapter: int
    status: str                     # "ok", "cached", "fallback" or "failed"
    source: Optional[str] = None    # name of the source that served it
    url: Optional[str] = None
    error: Optional[str] = None


class ChapterDownloader:
    def __init__(self, plan: ChapterPlan, store: ChapterStore, fetcher: Fetcher, reporter: Reporter):
        self.plan = plan
        self.store = store
        self.fetcher = fetcher
        self.reporter = reporter
        self.fetcher.on_retry = reporter.log

    def download(self, chapter: int) -> ChapterResult:
        if self.store.exists(chapter):
            return ChapterResult(chapter, "cached")

        self.reporter.started(chapter)
        errors = []
        url = None
        for index, source in enumerate(self.plan.candidates(chapter)):
            url = source.url_for(chapter)
            if url is None:
                errors.append(source.unavailable_reason(chapter))
                continue

            result = self.fetcher.fetch(url, parse=lambda html: source.parser.parse(html, chapter))
            if result.ok:
                self.store.write(chapter, result.value)
                return ChapterResult(chapter, "ok" if index == 0 else "fallback", source.name, url)
            errors.append(f"{source.name}: {result.error}")
            if not result.not_found:
                break   # already retried; a different source will not fix a server/network problem

        error = "; ".join(errors)
        self.reporter.log(f"FAILED chapter {chapter}: {error}")
        return ChapterResult(chapter, "failed", url=url, error=error)
