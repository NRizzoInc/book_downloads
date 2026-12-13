import tempfile
import unittest
from pathlib import Path

from bookdl.config import BookConfig
from bookdl.downloader import ChapterDownloader
from bookdl.fetcher import NOT_FOUND, FetchResult
from bookdl.parsing import PageParser
from bookdl.sources import CatalogSource, ChapterPlan
from bookdl.store import ChapterStore
from bookdl.volumes import VolumeMap

PARSER = {"content_selector": "#c", "title_selector": "h2"}
PAGE = b'<html><h2>Title</h2><div id="c"><p>one</p><p>two</p><script>x</script></div></html>'


class FakeFetcher:
    '''Maps url -> bytes (success) or an error string; mirrors Fetcher.fetch'''

    def __init__(self, pages):
        self.pages = pages
        self.requested = []
        self.on_retry = None

    def fetch(self, url, parse=None):
        self.requested.append(url)
        page = self.pages.get(url, NOT_FOUND)
        if isinstance(page, str):
            return FetchResult(error=page)
        return FetchResult(value=parse(page) if parse else page)


class SilentReporter:
    def started(self, chapter):
        pass

    def log(self, message):
        pass


def make_book(**overrides):
    config = dict(
        name="Test", first_chapter=1, last_chapter=5, output_dir=Path("."),
        source={"type": "template", "name": "main", "url_template": "http://x/{n}", "parser": PARSER,
                "fallbacks": [{"type": "template", "name": "teaser", "url_template": "http://x/{n}-teaser"}]},
    )
    config.update(overrides)
    return BookConfig(**config)


class PageParserTest(unittest.TestCase):
    def test_extracts_title_and_content_without_scripts(self):
        parsed = PageParser.from_config(PARSER).parse(PAGE, 7)
        self.assertEqual(parsed.title, "Title")
        self.assertIn("<p>one</p>", parsed.content_html)
        self.assertNotIn("script", parsed.content_html)

    def test_missing_title_falls_back_to_chapter_number(self):
        self.assertEqual(PageParser("#c").parse(PAGE, 7).title, "Chapter 7")

    def test_paragraph_mode_rebuilds_content(self):
        parsed = PageParser("#c", paragraph_selector="p").parse(PAGE, 1)
        self.assertEqual(parsed.content_html, "<p>one</p><p>two</p>")

    def test_missing_content_raises_so_the_fetch_is_retried(self):
        with self.assertRaises(ValueError):
            PageParser("#nope").parse(PAGE, 1)


class ChapterPlanTest(unittest.TestCase):
    def test_fallbacks_inherit_parser_and_overrides_replace_the_chain(self):
        override = {"chapters": [3], "source": {"type": "template", "name": "alt", "url_template": "http://y/{n}",
                                                 "parser": {"content_selector": ".other"}}}
        plan = ChapterPlan.from_config(make_book(overrides=[override]))

        self.assertEqual([s.name for s in plan.candidates(1)], ["main", "teaser"])
        self.assertEqual(plan.candidates(1)[1].parser, plan.candidates(1)[0].parser)
        self.assertEqual([s.name for s in plan.candidates(3)], ["alt"])

    def test_unknown_source_type_is_rejected(self):
        with self.assertRaises(ValueError):
            ChapterPlan.from_config(make_book(source={"type": "nope", "parser": PARSER}))


class ChapterDownloaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ChapterStore(Path(self.tmp.name))
        self.plan = ChapterPlan.from_config(make_book())

    def downloader(self, pages):
        self.fetcher = FakeFetcher(pages)
        return ChapterDownloader(self.plan, self.store, self.fetcher, SilentReporter())

    def test_primary_source_success(self):
        result = self.downloader({"http://x/1": PAGE}).download(1)
        self.assertEqual((result.status, result.source), ("ok", "main"))
        self.assertTrue(self.store.exists(1))

    def test_404_uses_fallback_source(self):
        result = self.downloader({"http://x/2-teaser": PAGE}).download(2)
        self.assertEqual((result.status, result.source), ("fallback", "teaser"))

    def test_all_sources_missing_is_a_tracked_failure(self):
        result = self.downloader({}).download(3)
        self.assertEqual(result.status, "failed")
        self.assertIn("main: " + NOT_FOUND, result.error)
        self.assertIn("teaser: " + NOT_FOUND, result.error)
        self.assertFalse(self.store.exists(3))

    def test_non_404_error_does_not_try_fallbacks(self):
        result = self.downloader({"http://x/4": "HTTP Error 500"}).download(4)
        self.assertEqual(result.status, "failed")
        self.assertEqual(self.fetcher.requested, ["http://x/4"])

    def test_cached_chapter_is_not_fetched(self):
        downloader = self.downloader({"http://x/1": PAGE})
        downloader.download(1)
        self.fetcher.requested.clear()
        self.assertEqual(downloader.download(1).status, "cached")
        self.assertEqual(self.fetcher.requested, [])


class CatalogSourceTest(unittest.TestCase):
    CATALOG = b'<a href="/b/chapter-10_111">x</a><a href="/b/chapter-11_222">y</a><a href="/other">z</a>'

    def source(self):
        return CatalogSource("cat", PageParser("#c"), "http://x/catalog", "a[href*='/chapter-']",
                             r"/chapter-(\d+)_\d+$", "http://x")

    def test_resolves_urls_from_catalog(self):
        source = self.source()
        source.prepare([10, 99], FakeFetcher({"http://x/catalog": self.CATALOG}))
        self.assertEqual(source.url_for(10), "http://x/b/chapter-10_111")
        self.assertIsNone(source.url_for(99))
        self.assertIn("not listed", source.unavailable_reason(99))

    def test_catalog_failure_is_reported_as_the_reason(self):
        source = self.source()
        source.prepare([10], FakeFetcher({"http://x/catalog": "HTTP Error 500"}))
        self.assertIn("could not load cat catalog", source.unavailable_reason(10))


class VolumeMapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ChapterStore(Path(self.tmp.name) / "html")
        self.volumes = VolumeMap.from_config([{"title": "A", "first": 1}, {"title": "B", "first": 4}])

    def names(self, chapters):
        return [p.name for p in self.volumes.assemble(chapters, self.store, Path(self.tmp.name) / "dividers")]

    def test_dividers_inserted_between_volumes_only(self):
        self.assertEqual(self.names(range(1, 6)), [
            "chapter-00001.html", "chapter-00002.html", "chapter-00003.html",
            "volume-01-end.html", "volume-02-start.html", "chapter-00004.html", "chapter-00005.html"])

    def test_missing_boundary_chapter_still_gets_dividers(self):
        names = self.names([1, 2, 3, 5])
        self.assertEqual(names[3:5], ["volume-01-end.html", "volume-02-start.html"])

    def test_no_volumes_means_no_dividers(self):
        self.assertEqual(len(VolumeMap([]).assemble([1, 2], self.store, Path(self.tmp.name))), 2)

    def test_divider_text(self):
        self.names(range(1, 6))
        text = (Path(self.tmp.name) / "dividers" / "volume-02-start.html").read_text()
        self.assertIn("<h1>Start of Volume 2</h1>", text)
        self.assertIn("<p>B</p>", text)

    def test_start_chapters_must_increase(self):
        with self.assertRaises(ValueError):
            VolumeMap.from_config([{"title": "A", "first": 5}, {"title": "B", "first": 2}])


if __name__ == "__main__":
    unittest.main()
