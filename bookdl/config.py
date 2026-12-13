'''Book description loaded from a JSON file (see Overgeared/book.json for a full example)'''
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List


@dataclass(frozen=True)
class BookConfig:
    name: str
    first_chapter: int
    last_chapter: int
    source: Dict[str, Any]                      # primary source, see sources.py
    author: str = "Unknown"
    language: str = "en"
    overrides: List[Dict[str, Any]] = field(default_factory=list)   # [{"chapters": [..], "source": {..}}]
    volumes: List[Dict[str, Any]] = field(default_factory=list)     # [{"title": .., "first": <chapter>}], in order
    exports: List[str] = field(default_factory=lambda: ["txt", "epub"])
    workers: int = 8                            # keep modest to avoid rate limiting
    max_retries: int = 5
    output_dir: Path = Path("SavedBooks")

    @classmethod
    def from_json(cls, path) -> "BookConfig":
        path = Path(path).resolve()
        raw = json.loads(path.read_text(encoding="utf-8"))
        missing = [key for key in ("name", "chapters", "source") if key not in raw]
        if missing:
            raise ValueError(f"{path}: missing required keys {missing}")
        output_dir = (path.parent / raw.get("output_dir", "../SavedBooks")).resolve()
        optional = {key: raw[key] for key in ("author", "language", "overrides", "volumes", "exports", "workers",
                                              "max_retries") if key in raw}
        return cls(
            name=raw["name"],
            first_chapter=raw["chapters"]["first"],
            last_chapter=raw["chapters"]["last"],
            source=raw["source"],
            output_dir=output_dir,
            **optional,
        )

    @property
    def chapter_numbers(self) -> range:
        return range(self.first_chapter, self.last_chapter + 1)

    # per-chapter cache; lets reruns resume
    @property
    def html_dir(self) -> Path:
        return self.output_dir / f"{self.name}_html"

    @property
    def failed_report_path(self) -> Path:
        return self.output_dir / f"{self.name}_failed_chapters.txt"

    @property
    def divider_dir(self) -> Path:
        return self.output_dir / f"{self.name}_volumes"
