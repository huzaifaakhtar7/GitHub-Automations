import os
import httpx
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator

class RepoInfo(BaseModel):
    name: str
    owner: str
    description: Optional[str] = None
    private: bool = False
    default_branch: str = "main"
    # Add more fields as needed

    @field_validator('owner', mode='before')
    @classmethod
    def parse_owner(cls, v):
        if isinstance(v, dict):
            return v.get('login')
        return v



class GitHubClient:
    """Async GitHub API client with basic error handling."""

    def __init__(self, token: Optional[str] = None):
        self.token = token or os.getenv("GITHUB_TOKEN")
        if not self.token:
            raise ValueError("GITHUB_TOKEN not set in environment")
        self.base_url = "https://api.github.com"
        self.headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"}
        self.client = httpx.AsyncClient(base_url=self.base_url, headers=self.headers, timeout=30.0)

    async def request(self, method: str, url: str, **kwargs) -> Dict[str, Any]:
        response = await self.client.request(method, url, **kwargs)
        if response.status_code >= 400:
            # Simple error handling, raise with details
            raise RuntimeError(f"GitHub API error {response.status_code}: {response.text}")
        # Some endpoints (e.g. DELETE /repos) return 204 No Content
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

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

    async def list_repos(self, visibility: str = "all", per_page: int = 30) -> List[RepoInfo]:
        params = {"visibility": visibility, "per_page": per_page}
        data = await self.request("GET", "/user/repos", params=params)
        return [RepoInfo(**item) for item in data]

    async def update_repo(
        self,
        owner: str,
        repo: str,
        new_name: Optional[str] = None,
        description: Optional[str] = None,
        private: Optional[bool] = None,
    ) -> RepoInfo:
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
