'''Summary of a run: which chapters used fallback sources and which failed (flagged for a human)'''
from pathlib import Path
from typing import List

from .downloader import ChapterResult


class RunReport:
    def __init__(self, results: List[ChapterResult], failed_path: Path):
        self.results = results
        self.failed_path = Path(failed_path)

    @property
    def failed(self) -> List[ChapterResult]:
        return [r for r in self.results if r.status == "failed"]

    def emit(self) -> None:
        by_source = {}
        for result in self.results:
            if result.status == "fallback":
                by_source.setdefault(result.source, []).append(result.chapter)
        for source, chapters in by_source.items():
            print(f"\nChapters served by fallback source '{source}': " + ", ".join(map(str, chapters)))

        failed = self.failed
        if not failed:
            self.failed_path.unlink(missing_ok=True)
            return
        self.failed_path.parent.mkdir(parents=True, exist_ok=True)
        self.failed_path.write_text("".join(f"{r.chapter}\t{r.url}\t{r.error}\n" for r in failed))
        print(f"\n!!! {len(failed)} chapter(s) FAILED and are missing from the book -- NEEDS HUMAN ATTENTION !!!")
        for r in failed:
            print(f"    chapter {r.chapter}: {r.url} ({r.error})")
        print(f"List saved to {self.failed_path}")
        print("Fix the cause (or save the chapter as chapter-<num>.html in the html dir) and rerun; "
              "finished chapters are cached.")
