'''HTTP access with browser impersonation (gets past Cloudflare) and retries'''
import os
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from curl_cffi import requests

NOT_FOUND = "HTTP Error 404"


@dataclass
class FetchResult:
    value: Any = None       # the parsed value (or raw bytes when no parser was given)
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def not_found(self) -> bool:
        return self.error == NOT_FOUND


class Fetcher:
    def __init__(self, max_retries: int = 5, timeout: int = 30, on_retry: Optional[Callable[[str], None]] = None):
        self.max_retries = max_retries
        self.timeout = timeout
        self.on_retry = on_retry or print
        self._session = None
        self._session_pid = None

    def _get_session(self):
        # sessions must not be shared across forked workers
        if self._session is None or self._session_pid != os.getpid():
            self._session = requests.Session(impersonate="chrome")
            self._session_pid = os.getpid()
        return self._session

    def fetch(self, url: str, parse: Optional[Callable[[bytes], Any]] = None) -> FetchResult:
        '''
        Gets a url and optionally parses it. 404s are permanent so they are not retried; anything
        else (including a parse error, which usually means a challenge page) is retried with backoff.
        '''
        error = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = self._get_session().get(url, timeout=self.timeout)
                if response.status_code == 404:
                    return FetchResult(error=NOT_FOUND)
                response.raise_for_status()
                return FetchResult(value=parse(response.content) if parse else response.content)
            except Exception as err:
                error = str(err)
                self.on_retry(f"Attempt {attempt}/{self.max_retries} failed for {url}: {error}")
                if attempt < self.max_retries:
                    time.sleep(2 ** attempt)
        return FetchResult(error=error)
