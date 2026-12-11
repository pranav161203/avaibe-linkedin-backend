"""Client for LinkedIn's Community Management API (versioned REST, Rest.li 2.0).

The base URL comes from LINKEDIN_API_BASE (common/conf.py): https://api.linkedin.com for the real API, or the local mock
(http://127.0.0.1:8002/mock-linkedin, dev_tools/mock_linkedin) while there is no API access. Everything else is identical, so code tested
against the mock works unchanged on the real API.

Rest.li 2.0 encoding: URNs inside List(…) and path segments are URL-encoded; the structure itself
(parentheses, commas, colons between keys) is sent as-is.
"""

from collections import Counter
from urllib.parse import quote

import httpx

from common import conf


class LinkedInAPIError(Exception):
    def __init__(self, status: int, body):
        self.status = status
        self.body = body
        msg = body.get("message") if isinstance(body, dict) else str(body)[:200]
        super().__init__(f"LinkedIn API {status}: {msg}")


def enc(urn: str) -> str:
    return quote(urn, safe="")


def rl_list(urns) -> str:
    return "List(" + ",".join(enc(u) for u in urns) + ")"


def endpoint_of(path: str) -> str:
    """'/rest/networkSizes/urn%3A…' -> 'networkSizes': the resource LinkedIn counts calls against."""
    return path.split("/rest/", 1)[-1].split("?", 1)[0].split("/", 1)[0]


def rl_time(start_ms: int, end_ms: int, granularity: str = "DAY") -> str:
    return f"(timeRange:(start:{start_ms},end:{end_ms}),timeGranularityType:{granularity})"


class LinkedInAPI:
    def __init__(self, token: str, base: str | None = None, version: str | None = None, timeout: float = 30):
        self.base = (base or conf.LINKEDIN_API_BASE).rstrip("/")
        self.version = version or conf.LINKEDIN_API_VERSION
        self.token = token
        # What this client used, for the usage page: calls per endpoint, and how many LinkedIn refused
        self.calls = 0
        self.by_endpoint: Counter[str] = Counter()
        self.throttled = 0  # 429: a daily limit was reached
        self.failed = 0  # other errors
        self.http = httpx.Client(timeout=timeout)

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}", "Linkedin-Version": self.version, "X-Restli-Protocol-Version": "2.0.0"}

    def get(self, path: str, query: str = "") -> dict:
        """path like '/rest/posts' (already encoded segments); query already in Rest.li form."""
        url = f"{self.base}{path}" + (f"?{query}" if query else "")
        self.calls += 1
        self.by_endpoint[endpoint_of(path)] += 1
        return self._answer(self.http.get(url, headers=self._headers()))[0]

    def post(self, path: str, body: dict, query: str = "") -> tuple[dict, str]:
        """A JSON POST (creating a post, starting an upload). Returns (body, the created entity's id from x-restli-id)."""
        url = f"{self.base}{path}" + (f"?{query}" if query else "")
        self.calls += 1
        self.by_endpoint[endpoint_of(path)] += 1
        return self._answer(self.http.post(url, json=body, headers=self._headers()))

    def upload(self, url: str, data: bytes) -> None:
        """Send a file's bytes to the upload URL LinkedIn gave (images)."""
        self.calls += 1
        self.by_endpoint["upload"] += 1
        self._answer(self.http.put(url, content=data, headers={"Authorization": f"Bearer {self.token}"}))

    def _answer(self, r: httpx.Response) -> tuple[dict, str]:
        try:
            body = r.json()
        except ValueError:
            body = r.text
        if r.status_code == 429:
            self.throttled += 1
        elif r.status_code >= 400:
            self.failed += 1
        if r.status_code >= 400:
            raise LinkedInAPIError(r.status_code, body)
        return (body if isinstance(body, dict) else {}), r.headers.get("x-restli-id", "")

    def all_pages(self, path: str, query: str, count: int = 100) -> list[dict]:
        out, start = [], 0
        while True:
            page = self.get(path, f"{query}&count={count}&start={start}")
            els = page.get("elements", [])
            out.extend(els)
            if len(els) < count or not page.get("paging", {}).get("links"):
                return out
            start += count

    def close(self):
        self.http.close()
