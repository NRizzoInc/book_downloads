'''
    Groups chapters into volumes and inserts "End of Volume X" / "Start of Volume Y" pages where
    one volume gives way to the next. A volume only needs its first chapter; it runs until the next
    volume starts, and the last volume runs to the end of the book.
'''
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .store import ChapterStore


@dataclass(frozen=True)
class Volume:
    number: int
    title: str
    first_chapter: int


class VolumeMap:
    def __init__(self, volumes: List[Volume]):
        firsts = [v.first_chapter for v in volumes]
        if firsts != sorted(set(firsts)):
            raise ValueError(f"volume start chapters must be strictly increasing, got {firsts}")
        self.volumes = volumes

    @classmethod
    def from_config(cls, entries: List[Dict]) -> "VolumeMap":
        '''entries: [{"title": ..., "first": <chapter>}, ...] in volume order; numbered from 1'''
        return cls([Volume(i, entry["title"], entry["first"]) for i, entry in enumerate(entries, start=1)])

    def volume_of(self, chapter: int) -> Optional[Volume]:
        current = None
        for volume in self.volumes:
            if volume.first_chapter > chapter:
                break
            current = volume
        return current

    def assemble(self, chapters: Iterable[int], store: ChapterStore, divider_dir: Path) -> List[Path]:
        '''
        Ordered html files for the book: the chapters with divider pages at each volume change.
        Dividers are based on the chapters actually present, so a missing chapter never drops one.
        The very start of the book gets no divider.
        '''
        files: List[Path] = []
        first_chapter = True
        previous: Optional[Volume] = None
        for chapter in sorted(chapters):
            volume = self.volume_of(chapter)
            if not first_chapter and volume != previous:
                if previous is not None:
                    files.append(self._write_divider(divider_dir, previous, "End"))
                if volume is not None:
                    files.append(self._write_divider(divider_dir, volume, "Start"))
            files.append(store.path(chapter))
            previous = volume
            first_chapter = False
        return files

    @staticmethod
    def _write_divider(directory: Path, volume: Volume, kind: str) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        heading = escape(f"{kind} of Volume {volume.number}")
        path = directory / f"volume-{volume.number:02d}-{kind.lower()}.html"
        path.write_text(
            f"<html><head><title>{heading}</title></head><body>\n<h1>{heading}</h1>\n"
            f"<p>{escape(volume.title)}</p>\n</body></html>", encoding="utf-8")
        return path
