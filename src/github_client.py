import asyncio
import re
import time
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, field_validator

from src.github_auth import get_token

# Extra attempts after a 5xx, a network error or a short rate-limit wait.
MAX_RETRIES = 3
# Rate-limit waits longer than this fail straight away with a clear message.
MAX_RATE_LIMIT_WAIT = 60
# Only methods that are safe to repeat are retried after a 5xx / network error;
# a POST may already have been applied (e.g. the repo was created).
IDEMPOTENT_METHODS = {"GET", "HEAD", "PUT", "PATCH", "DELETE"}


class GitHubAPIError(RuntimeError):
    """A GitHub API call failed; ``status_code`` holds the HTTP status."""

    def __init__(self, status_code: int, message: str):
        super().__init__(f"GitHub API error {status_code}: {message}")
        self.status_code = status_code


class RepoInfo(BaseModel):
    name: str
    owner: str
    description: Optional[str] = None
    private: bool = False
    default_branch: str = "main"
    html_url: Optional[str] = None
    # Add more fields as needed

    @field_validator('owner', mode='before')
    @classmethod
    def parse_owner(cls, v):
        if isinstance(v, dict):
            return v.get('login')
        return v


def next_page_url(link_header: Optional[str]) -> Optional[str]:
    """Return the rel="next" URL from a GitHub ``Link`` header, if any."""
    for part in (link_header or "").split(","):
        match = re.search(r'<([^>]+)>\s*;\s*rel="next"', part)
        if match:
            return match.group(1)
    return None


def rate_limit_wait(response: httpx.Response) -> Optional[float]:
    """Seconds to wait before retrying a rate-limited response, or None if it is not one."""
    if response.status_code not in (403, 429):
        return None
    retry_after = response.headers.get("Retry-After", "")
    if retry_after.isdigit():
        return float(retry_after)
    if response.headers.get("X-RateLimit-Remaining") == "0":
        reset = response.headers.get("X-RateLimit-Reset", "")
        return max(0.0, int(reset) - time.time()) + 1 if reset.isdigit() else 60.0
    # 429 without headers: GitHub asks to wait at least a minute (secondary limit).
    return 60.0 if response.status_code == 429 else None


def _json(response: httpx.Response) -> Any:
    # Some endpoints (e.g. DELETE /repos) return 204 No Content
    if response.status_code == 204 or not response.content:
        return {}
    return response.json()


class GitHubClient:
    """Async GitHub API client with error handling, retries, rate limits and pagination."""

    def __init__(self, token: Optional[str] = None, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.token = token or get_token()
        if not self.token:
            raise ValueError("No GitHub token: log in first or set GITHUB_TOKEN in .env")
        self.base_url = "https://api.github.com"
        self.headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"}
        self.client = httpx.AsyncClient(base_url=self.base_url, headers=self.headers, timeout=30.0, transport=transport)
        self._sleep = asyncio.sleep

    async def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Send a request, waiting out rate limits and retrying 5xx / network errors."""
        retryable = method.upper() in IDEMPOTENT_METHODS
        for attempt in range(MAX_RETRIES + 1):
            last = attempt == MAX_RETRIES
            try:
                response = await self.client.request(method, url, **kwargs)
            except httpx.TransportError:
                if last or not retryable:
                    raise
                await self._sleep(2 ** attempt)
                continue
            wait = rate_limit_wait(response)
            if wait is not None:
                # Rate-limited requests were not processed, so every method can be retried.
                if last or wait > MAX_RATE_LIMIT_WAIT:
                    raise GitHubAPIError(
                        response.status_code,
                        f"rate limit exceeded – try again in {int(wait)} s. {response.text}",
                    )
                await self._sleep(wait)
                continue
            if response.status_code >= 500 and retryable and not last:
                await self._sleep(2 ** attempt)
                continue
            if response.status_code >= 400:
                raise GitHubAPIError(response.status_code, response.text)
            return response
        raise AssertionError("unreachable")

    async def request(self, method: str, url: str, **kwargs) -> Any:
        return _json(await self._send(method, url, **kwargs))

    async def paginate(self, url: str, params: Optional[Dict[str, Any]] = None, limit: Optional[int] = None) -> List[Any]:
        """GET every page of a list endpoint by following the ``Link: rel="next"`` header."""
        items: List[Any] = []
        next_url: Optional[str] = url
        next_params: Optional[Dict[str, Any]] = {"per_page": 100, **(params or {})}
        while next_url:
            response = await self._send("GET", next_url, params=next_params)
            page = _json(response)
            # Search-style endpoints wrap the list, e.g. {"total_count": 3, "items": [...]}
            if isinstance(page, dict):
                page = next((v for v in page.values() if isinstance(v, list)), [])
            items.extend(page)
            if limit is not None and len(items) >= limit:
                return items[:limit]
            # The next URL already carries the query string
            next_url, next_params = next_page_url(response.headers.get("Link")), None
        return items

    # Repository CRUD methods -------------------------------------------------
    async def create_repo(self, name: str, description: str = "", private: bool = False, auto_init: bool = True) -> RepoInfo:
        payload = {"name": name, "description": description, "private": private, "auto_init": auto_init}
        data = await self.request("POST", "/user/repos", json=payload)
        if not isinstance(data, dict):
            raise RuntimeError(f"Unexpected response format for create_repo: {data!r}")
        return RepoInfo(**data)

    async def get_repo(self, owner: str, repo: str) -> RepoInfo:
        data = await self.request("GET", f"/repos/{owner}/{repo}")
        if not isinstance(data, dict):
            raise RuntimeError(f"Unexpected response format for get_repo: {data!r}")
        return RepoInfo(**data)

    async def list_repos(self, visibility: str = "all", limit: int = 30) -> List[RepoInfo]:
        params = {"visibility": visibility, "per_page": min(max(limit, 1), 100)}
        data = await self.paginate("/user/repos", params=params, limit=limit)
        return [RepoInfo(**item) for item in data]

    async def update_repo(
        self,
        owner: str,
        repo: str,
        new_name: Optional[str] = None,
        description: Optional[str] = None,
        private: Optional[bool] = None,
    ) -> RepoInfo:
        # Only send what changes – a missing "private" keeps the current visibility.
        payload: Dict[str, Any] = {}
        if new_name is not None:
            payload["name"] = new_name
        if description is not None:
            payload["description"] = description
        if private is not None:
            payload["private"] = private
        data = await self.request("PATCH", f"/repos/{owner}/{repo}", json=payload)
        return RepoInfo(**data)

    async def delete_repo(self, owner: str, repo: str, confirm: bool = False) -> None:
        if not confirm:
            raise ValueError("Deletion requires explicit confirm=True")
        await self.request("DELETE", f"/repos/{owner}/{repo}")

    async def close(self):
        await self.client.aclose()
