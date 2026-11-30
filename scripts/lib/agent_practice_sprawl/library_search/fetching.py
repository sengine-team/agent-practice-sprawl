"""The HTTP side of the library search: GET a registry answer, read its fields.

Only ``agent-practice-sprawl library-search`` reaches this code; see ``library_search``
for the privacy rules. Requests carry the generic ``USER_AGENT`` and no
credentials, follow redirects to ``https://`` only, and crates.io gets at most
one request a second through ``throttled``.
"""

from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Final, Protocol, override
from urllib.parse import urlsplit

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from contextlib import AbstractContextManager
    from typing import IO

type Fetch = Callable[[str], bytes]

USER_AGENT: Final = "agent-practice-sprawl-library-search"
TIMEOUT: Final = 15.0
CRATES_HOST: Final = "crates.io"
CRATES_INTERVAL: Final = 1.0
"""Seconds between two crates.io requests."""


class FetchError(OSError):
    """A request failed: no network, an HTTP error status, or a timeout."""


class _Readable(Protocol):
    def read(self) -> bytes: ...


class Opener(Protocol):
    def __call__(
        self, request: urllib.request.Request, /, *, timeout: float
    ) -> AbstractContextManager[_Readable]: ...


class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only when it leads to an ``https://`` URL."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not newurl.lower().startswith("https://"):
            raise urllib.error.URLError(
                f"refused a redirect to a non-https URL ({urlsplit(newurl).scheme})"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def https_only_open(
    request: urllib.request.Request, /, *, timeout: float
) -> AbstractContextManager[_Readable]:
    """``urlopen`` that follows redirects to ``https://`` only."""
    return urllib.request.build_opener(HttpsOnlyRedirect).open(request, timeout=timeout)


def http_fetch(url: str, *, opener: Opener = https_only_open) -> bytes:
    """GET ``url`` with the generic user agent and no credentials of any kind."""
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    try:
        with opener(request, timeout=TIMEOUT) as response:
            return response.read()
    except (OSError, http.client.HTTPException) as error:
        raise FetchError(
            f"{urlsplit(url).hostname}: {str(error) or type(error).__name__}"
        ) from error


def throttled(
    fetch: Fetch,
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Fetch:
    """Wrap ``fetch`` so crates.io sees at most one request a second."""
    last: list[float] = []

    def wrapped(url: str) -> bytes:
        if urlsplit(url).hostname == CRATES_HOST:
            if last and (wait := CRATES_INTERVAL - (clock() - last[0])) > 0:
                sleep(wait)
            last[:] = [clock()]
        return fetch(url)

    return wrapped


def get_json(fetch: Fetch, url: str) -> dict[str, object]:
    body: object = json.loads(fetch(url))
    if not is_object(body):
        raise ValueError(f"{urlsplit(url).hostname}: the answer is not a JSON object")
    return body


def int_field(obj: Mapping[str, object], key: str) -> int:
    value = obj.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return int(value) if isinstance(value, str) and value.isdigit() else 0


def obj_field(obj: Mapping[str, object], key: str) -> dict[str, object]:
    value = obj.get(key)
    return value if is_object(value) else {}


def objects_field(obj: Mapping[str, object], key: str) -> list[dict[str, object]]:
    value = obj.get(key)
    return [item for item in value if is_object(item)] if is_list(value) else []
