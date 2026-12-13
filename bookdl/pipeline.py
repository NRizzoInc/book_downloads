'''Wires everything together: plan -> split cached -> prepare sources -> download -> report -> export'''
from typing import List, Optional

from .config import BookConfig
from .downloader import ChapterResult
from .exporters import build_exporters
from .fetcher import Fetcher
from .parallel import ParallelDownloader
from .report import RunReport
from .sources import ChapterPlan
from .store import ChapterStore
from .volumes import VolumeMap

class Pipeline:
    def __init__(self, book: BookConfig, fetcher: Optional[Fetcher] = None):
        self.book = book
        self.fetcher = fetcher or Fetcher(max_retries=book.max_retries)
        self.plan = ChapterPlan.from_config(book)
        self.store = ChapterStore(book.html_dir)
        self.exporters = build_exporters(book.exports)     # validated up front, before any downloading
        self.volumes = VolumeMap.from_config(book.volumes)

    def run(self) -> int:
        '''Returns a process exit code: 0 when every chapter is in the book, 1 otherwise'''
        chapters = list(self.book.chapter_numbers)
        results: List[ChapterResult] = [ChapterResult(c, "cached") for c in chapters if self.store.exists(c)]
        # cached chapters are skipped up front so the progress bar only counts real downloads
        todo = [c for c in chapters if not self.store.exists(c)]
        print(f"{len(results)} chapters already cached, {len(todo)} to download")

        if todo:
            self.plan.prepare(todo, self.fetcher)
            results += ParallelDownloader(self.plan, self.store, self.fetcher,
                                          self.book.workers, self.book.name).run(todo)
        results.sort(key=lambda r: r.chapter)

        report = RunReport(results, self.book.failed_report_path)
        report.emit()

        chapter_files = self.volumes.assemble((r.chapter for r in results if r.status != "failed"),
                                              self.store, self.book.divider_dir)
        self.book.output_dir.mkdir(parents=True, exist_ok=True)
        for exporter in self.exporters:
            path = exporter.export(self.book, chapter_files)
            print(f"Saved {len(chapter_files)} pages to {path}")
        return 1 if report.failed else 0
