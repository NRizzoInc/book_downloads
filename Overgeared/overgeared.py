'''
    Converts html file from specific url to text
'''
import os
import sys
import subprocess
import math
path_to_script_dir = os.path.dirname(os.path.abspath(__file__))
path_to_main_dir = os.path.join(path_to_script_dir, "../")
sys.path.append(path_to_main_dir)
from numberHelper import * # contains some useful functions 
from numberHelper import * # contains some useful functions 

# pip necessary modules 
# piped_modules = subprocess.check_output(['python', '-m', 'pip', 'list']).decode()
# if 'bs4' not in piped_modules: subprocess.call("python -m pip install bs4")
# if 'unidecode' not in piped_modules: subprocess.call("python -m pip install unidecode")

import re
import shutil
import time
import queue
from html import escape
from multiprocessing import Pool, Queue, TimeoutError as MPTimeoutError
from curl_cffi import requests # impersonates a real browser's TLS fingerprint to get past Cloudflare
from bs4 import BeautifulSoup
from unidecode import unidecode
from html_to_epub import html_files_to_epub
from tqdm import tqdm
path_to_script_dir = os.path.dirname(os.path.abspath(__file__))

BOOK_NAME = "Overgeared"


# https://novels77.com/storm/page-1-10011805.html
url_base = "https://novelfull.com/overgeared/chapter-"
ending_num_base = 10011805
url_list = []

# Chapters missing from novelfull (1133 does not exist there, 1733 is only a teaser).
# They are skipped in the normal flow and pulled from webnovel instead.
WEBNOVEL_CATALOG_URL = "https://m.webnovel.com/book/og._32876165108200605/catalog"
WEBNOVEL_CHAPTERS = (1133, 1733)

# Parse through all urls and add them to list
for chapter_num in range(1, 2059): # there are 2059 chapters/pages
    if chapter_num in WEBNOVEL_CHAPTERS:
        continue
    
    ending_num = ending_num_base + chapter_num - 1 # subtract 1 to account for starting at 1 (not zero)  
    full_url = url_base + "{0}.html".format(chapter_num)
    url_list.append(full_url)


# print(url_list)
#---------------------------DONE GETTING ALL LINKS-----------------------#


#-----------------PULL TEXT FROM EACH URL----------------------#
NUM_WORKERS = 8     # keep modest to avoid rate limiting
MAX_RETRIES = 5

path_to_saved_books = os.path.join(path_to_script_dir, '../SavedBooks')
path_to_html_dir = os.path.join(path_to_saved_books, f"{BOOK_NAME}_html") # per-chapter cache, lets reruns resume
path_to_txt_file = os.path.join(path_to_saved_books, f"{BOOK_NAME} (Omnibus)")
path_to_epub_file = os.path.join(path_to_saved_books, f"{BOOK_NAME}.epub")
path_to_failed_file = os.path.join(path_to_saved_books, f"{BOOK_NAME}_failed_chapters.txt")

NOT_FOUND = "HTTP Error 404"

_session = None     # one session per worker process
_events = None      # queue the workers use to report progress to the main process

def init_worker(events):
    global _events
    _events = events

def emit(kind, payload):
    '''kind is "start" (chapter number) or "log" (message to show above the progress bar)'''
    if _events is not None:
        _events.put((kind, payload))
    elif kind == "log":
        print(payload)

def chapter_number(url):
    return int(re.search(r"chapter-(\d+)", url).group(1))

def chapter_html_path(chapter):
    return os.path.join(path_to_html_dir, f"chapter-{chapter:05d}.html")

def teaser_url(url):
    '''Some chapters are only published as chapter-<num>-teaser.html'''
    return url.replace(".html", "-teaser.html")

def parse_novelfull(url, html):
    '''Returns (title, content_html) from a novelfull chapter page'''
    soup = BeautifulSoup(html, features="html.parser")
    content = soup.find("div", id="chapter-content")
    if content is None:
        raise ValueError("chapter-content div not found")
    for tag in content(["script", "style"]):
        tag.extract()    # rip it out
    title_tag = soup.select_one("a.chapter-title")
    title = title_tag.get_text(strip=True) if title_tag else f"Chapter {chapter_number(url)}"
    return title, content.decode_contents()

def parse_webnovel(url, html):
    '''Returns (title, content_html) from a webnovel chapter page'''
    soup = BeautifulSoup(html, features="html.parser")
    content = soup.select_one(".cha-words")
    paragraphs = [p.get_text(strip=True) for p in content.find_all("p")] if content else []
    if not paragraphs:
        raise ValueError("no chapter paragraphs found (locked or layout changed?)")
    body = "".join(f"<p>{escape(paragraph)}</p>" for paragraph in paragraphs)
    return f"Chapter {chapter_number(url)}", body

def get_webnovel_urls(chapters):
    '''Maps chapter number -> webnovel url using the catalog page (the urls contain unguessable ids)'''
    response = requests.Session(impersonate="chrome").get(WEBNOVEL_CATALOG_URL, timeout=60)
    response.raise_for_status()
    soup = BeautifulSoup(response.content, features="html.parser")
    found = {}
    for link in soup.select("a[href*='/chapter-']"):
        match = re.search(r"/chapter-(\d+)_\d+$", link["href"])
        if match:
            found[int(match.group(1))] = "https://m.webnovel.com" + link["href"]
    return {chapter: found[chapter] for chapter in chapters if chapter in found}

def get_chapter(url):
    '''
    Returns ((title, content_html), error) for one url. 404s are not retried since they are
    permanent; anything else is retried with exponential backoff.
    '''
    global _session
    if _session is None:
        _session = requests.Session(impersonate="chrome")
    parse = parse_webnovel if "webnovel.com" in url else parse_novelfull

    error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = _session.get(url, timeout=30)
            if response.status_code == 404:
                return None, NOT_FOUND
            response.raise_for_status()
            return parse(url, response.content), None
        except Exception as err:
            error = str(err)
            emit("log", f"Attempt {attempt}/{MAX_RETRIES} failed for {url}: {error}")
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)
    return None, error

def fetch_chapter(url):
    '''Downloads one chapter into the html cache and returns a status dict (never raises)'''
    path = chapter_html_path(chapter_number(url))
    result = {"chapter": chapter_number(url), "url": url, "status": "ok", "error": None}
    if os.path.exists(path):
        result["status"] = "cached"
        return result

    emit("start", result["chapter"])
    chapter, error = get_chapter(url)
    if chapter is None and error == NOT_FOUND and "webnovel.com" not in url:
        chapter, teaser_error = get_chapter(teaser_url(url))
        if chapter is not None:
            result["url"] = teaser_url(url)
            result["status"] = "teaser"
        else:
            error = f"{error} (teaser url also failed: {teaser_error})"

    if chapter is None:
        result["status"] = "failed"
        result["error"] = error
        emit("log", f"FAILED {url}: {error}")
        return result

    title, content_html = chapter
    with open(path, "w", encoding="utf-8") as html_file:
        html_file.write(f"<html><head><title>{escape(title)}</title></head><body><h1>{escape(title)}</h1>{content_html}</body></html>")
    return result

def report_results(results):
    '''Prints a summary and writes failed chapters to a file for a human to look at'''
    teasers = [r for r in results if r["status"] == "teaser"]
    failed = [r for r in results if r["status"] == "failed"]

    if teasers:
        print("\nChapters only available as teasers: " + ", ".join(str(r["chapter"]) for r in teasers))

    if failed:
        with open(path_to_failed_file, "w") as failed_file:
            for r in failed:
                failed_file.write(f"{r['chapter']}\t{r['url']}\t{r['error']}\n")
        print(f"\n!!! {len(failed)} chapter(s) FAILED and are missing from the book -- NEEDS HUMAN ATTENTION !!!")
        for r in failed:
            print(f"    chapter {r['chapter']}: {r['url']} ({r['error']})")
        print(f"List saved to {os.path.abspath(path_to_failed_file)}")
        print("Fix the cause (or save the chapter as chapter-<num>.html in the html dir) and rerun; finished chapters are cached.")
    elif os.path.exists(path_to_failed_file):
        os.remove(path_to_failed_file)
    return failed


def download_chapters(urls):
    '''Downloads all urls in parallel while showing a progress bar and the chapters in flight'''
    events = Queue()
    bar = tqdm(total=len(urls), desc=BOOK_NAME, unit="ch", position=0)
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
    with Pool(NUM_WORKERS, initializer=init_worker, initargs=(events,)) as pool:
        pending = pool.imap_unordered(fetch_chapter, urls)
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
            finished.add(result["chapter"])
            active.discard(result["chapter"])
            bar.update()
            show_active()
    drain_events(timeout=0.2)   # logs still in flight when the last result arrived
    status.close()
    bar.close()
    return results


if __name__ == "__main__":
    os.makedirs(path_to_html_dir, exist_ok=True)

    # Resolve the webnovel urls up front; unresolved chapters are reported as failures
    webnovel_urls = {}
    webnovel_error = None
    missing = [n for n in WEBNOVEL_CHAPTERS if not os.path.exists(chapter_html_path(n))]
    if missing:
        try:
            webnovel_urls = get_webnovel_urls(missing)
        except Exception as err:
            webnovel_error = f"could not load webnovel catalog: {err}"
    results = []
    webnovel_tasks = []
    for chapter in WEBNOVEL_CHAPTERS:
        if chapter not in missing:
            results.append({"chapter": chapter, "url": None, "status": "cached", "error": None})
        elif chapter in webnovel_urls:
            webnovel_tasks.append(webnovel_urls[chapter])
        else:
            results.append({"chapter": chapter, "url": WEBNOVEL_CATALOG_URL, "status": "failed",
                            "error": webnovel_error or "chapter not listed in webnovel catalog"})

    # Cached chapters are skipped up front so the progress bar only counts real downloads
    to_download = []
    for url in url_list + webnovel_tasks:
        if os.path.exists(chapter_html_path(chapter_number(url))):
            results.append({"chapter": chapter_number(url), "url": url, "status": "cached", "error": None})
        else:
            to_download.append(url)
    print(f"{len(results)} chapters already cached, {len(to_download)} to download")
    if to_download:
        results += download_chapters(to_download)
    results.sort(key=lambda r: r["chapter"])

    failed = report_results(results)

    chapter_files = [chapter_html_path(r["chapter"]) for r in results if r["status"] != "failed"]

    # Save text converted html to a file
    book = []
    for chapter_file in tqdm(chapter_files, desc="Building text", unit="ch"):
        with open(chapter_file, encoding="utf-8") as html_file:
            book.append(BeautifulSoup(html_file.read(), features="html.parser").get_text().strip())
    with open(path_to_txt_file, 'w+') as write_file:
        write_file.write(unidecode("\n".join(book)))

    html_files_to_epub(chapter_files, path_to_epub_file, title=BOOK_NAME, author="Park Saenal", show_progress=True)
    print(f"Saved {len(chapter_files)} chapters to {os.path.abspath(path_to_epub_file)}")

    sys.exit(1 if failed else 0)

