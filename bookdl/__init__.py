'''Generic book downloader: json config in, cached chapter html + txt/epub out'''
from .config import BookConfig
from .pipeline import Pipeline

__all__ = ["BookConfig", "Pipeline"]
