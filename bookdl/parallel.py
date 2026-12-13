'''
    Parallel download with a tqdm progress bar and a collapsing "currently downloading" line below it.
    Workers report to the main process through a queue so only the main process draws.
'''
import queue
import shutil
from multiprocessing import Pool, Queue, TimeoutError as MPTimeoutError
from typing import List

from tqdm import tqdm

from .downloader import ChapterDownloader, ChapterResult
from .fetcher import Fetcher
from .sources import ChapterPlan
from .store import ChapterStore


class WorkerReporter:
    '''Used inside worker processes; prints directly when there is no queue (e.g. single process use)'''

    def __init__(self, events=None):
        self.events = events

    def started(self, chapter: int) -> None:
        if self.events is not None:
            self.events.put(("start", chapter))

    def log(self, message: str) -> None:
        if self.events is not None:
            self.events.put(("log", message))
        else:
            print(message)


_downloader = None  # set once per worker process


def _init_worker(downloader: ChapterDownloader) -> None:
    global _downloader
    _downloader = downloader


def _download(chapter: int) -> ChapterResult:
    return _downloader.download(chapter)


class ParallelDownloader:
    def __init__(self, plan: ChapterPlan, store: ChapterStore, fetcher: Fetcher, workers: int, label: str):
        self.plan = plan
        self.store = store
        self.fetcher = fetcher
        self.workers = workers
        self.label = label

    def run(self, chapters: List[int]) -> List[ChapterResult]:
        events = Queue()
        downloader = ChapterDownloader(self.plan, self.store, self.fetcher, WorkerReporter(events))
        bar = tqdm(total=len(chapters), desc=self.label, unit="ch", position=0)
        # second "bar" used only as a status line below the real one; it disappears when closed
        status = tqdm(total=0, position=1, bar_format="{desc}", leave=False)
        active = set()
        finished = set()
        results = []

        def show_active():
            text = "Downloading: " + (", ".join(map(str, sorted(active))) or "-")
            width = shutil.get_terminal_size().columns - 1
            status.set_description_str(text if len(text) <= width else text[:width - 3] + "...")

        def drain_events(timeout=0):
            try:
                while True:
                    kind, payload = events.get(timeout=timeout) if timeout else events.get_nowait()
                    if kind == "log":
                        tqdm.write(payload)
                    elif payload not in finished:   # a late "start" must not resurrect a finished chapter
                        active.add(payload)
            except queue.Empty:
                pass

        show_active()
        with Pool(self.workers, initializer=_init_worker, initargs=(downloader,)) as pool:
            pending = pool.imap_unordered(_download, chapters)
            while True:
                try:
                    result = pending.next(timeout=0.2)
                except MPTimeoutError:
                    drain_events()
                    show_active()
                    continue
                except StopIteration:
                    break
                drain_events()
                results.append(result)
                finished.add(result.chapter)
                active.discard(result.chapter)
                bar.update()
                show_active()
        drain_events(timeout=0.2)   # logs still in flight when the last result arrived
        status.close()
        bar.close()
        return results
