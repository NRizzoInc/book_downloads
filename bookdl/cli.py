'''Command line entry point: bookdl <book>, where <book> is any folder in the repo containing a valid book.json'''
import argparse
import sys
from pathlib import Path
from typing import Dict, Optional, Sequence

from .config import BookConfig
from .pipeline import Pipeline

REPO_ROOT = Path(__file__).resolve().parent.parent
BOOK_FILE = "book.json"


def discover_books(root: Path = REPO_ROOT) -> Dict[str, BookConfig]:
    '''Maps lower-cased folder name -> config for every direct subfolder with a valid book.json'''
    books = {}
    for config_path in sorted(root.glob(f"*/{BOOK_FILE}")):
        try:
            books[config_path.parent.name.lower()] = BookConfig.from_json(config_path)
        except (ValueError, KeyError, TypeError) as err:
            print(f"warning: ignoring {config_path}: {err!r}", file=sys.stderr)
    return books


def main(argv: Optional[Sequence[str]] = None) -> None:
    books = discover_books()
    parser = argparse.ArgumentParser(description="Download a book and build its txt/epub outputs")
    parser.add_argument("book", type=str.lower, choices=sorted(books), metavar="book",
                        help=f"book to build, one of: {', '.join(sorted(books)) or '(none found)'}")
    args = parser.parse_args(argv)
    sys.exit(Pipeline(books[args.book]).run())
