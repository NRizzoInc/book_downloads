'''Output formats. Add one by subclassing Exporter and registering it under the name used in "exports".'''
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, List, Type

from bs4 import BeautifulSoup
from tqdm import tqdm
from unidecode import unidecode

from .config import BookConfig
from .html_to_epub import html_files_to_epub

EXPORTERS: Dict[str, Type["Exporter"]] = {}


def register_exporter(name: str):
    def decorator(cls):
        EXPORTERS[name] = cls
        return cls
    return decorator


class Exporter(ABC):
    @abstractmethod
    def export(self, book: BookConfig, chapter_files: List[Path]) -> Path:
        '''Writes the output for the given chapter html files (in order) and returns its path'''


@register_exporter("txt")
class TextExporter(Exporter):
    def export(self, book, chapter_files):
        text = []
        for chapter_file in tqdm(chapter_files, desc="Building text", unit="ch"):
            soup = BeautifulSoup(chapter_file.read_text(encoding="utf-8"), features="html.parser")
            if soup.title:
                soup.title.decompose()     # the <h1> already holds the title
            text.append(soup.get_text().strip())
        path = book.output_dir / f"{book.name} (Omnibus)"
        path.write_text(unidecode("\n".join(text)))
        return path


@register_exporter("epub")
class EpubExporter(Exporter):
    def export(self, book, chapter_files):
        path = book.output_dir / f"{book.name}.epub"
        html_files_to_epub(chapter_files, path, title=book.name, author=book.author,
                           language=book.language, show_progress=True)
        return path


def build_exporters(names: List[str]) -> List[Exporter]:
    unknown = [name for name in names if name not in EXPORTERS]
    if unknown:
        raise ValueError(f"unknown exports {unknown}, expected any of {sorted(EXPORTERS)}")
    return [EXPORTERS[name]() for name in names]
