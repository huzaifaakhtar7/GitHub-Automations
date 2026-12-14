import asyncio
import os
from unittest.mock import AsyncMock, patch
import pytest
from src.github_client import GitHubClient, RepoInfo

@pytest.fixture
def mock_client():
    async def mock_request(method, url, **kwargs):
        # Simplified mock responses based on URL
        if method == "POST" and url == "/user/repos":
            return {"name": kwargs["json"]["name"], "owner": {"login": "testuser"}, "description": kwargs["json"]["description"], "private": kwargs["json"]["private"], "default_branch": "main"}
        if method == "GET" and url.startswith("/repos/"):
            parts = url.split('/')
            owner, repo = parts[2], parts[3]
            return {"name": repo, "owner": {"login": owner}, "description": "A repo", "private": False, "default_branch": "main"}
        if method == "GET" and url == "/user/repos":
            return []
        if method == "PATCH":
            return {"name": kwargs["json"].get("name", "repo"), "owner": {"login": "testuser"}, "description": kwargs["json"].get("description", ""), "private": kwargs["json"].get("private", False), "default_branch": "main"}
        if method == "DELETE":
            return {}
        raise RuntimeError("Unexpected request")
    # Return the coroutine function itself (no extra call)
    return mock_request

@pytest.mark.asyncio
async def test_create_repo(mock_client):
    with patch.object(GitHubClient, "__init__", lambda self, token=None: None):
        client = GitHubClient()
        client.request = AsyncMock(side_effect=mock_client)
        repo = await client.create_repo(name="myrepo", description="test", private=True)
        assert isinstance(repo, RepoInfo)
        assert repo.name == "myrepo"
        assert repo.private is True

@pytest.mark.asyncio
async def test_get_repo(mock_client):
    with patch.object(GitHubClient, "__init__", lambda self, token=None: None):
        client = GitHubClient()
        client.request = AsyncMock(side_effect=mock_client)
        repo = await client.get_repo(owner="alice", repo="proj")
        assert repo.owner == "alice"
        assert repo.name == "proj"

@pytest.mark.asyncio
async def test_update_repo(mock_client):
    with patch.object(GitHubClient, "__init__", lambda self, token=None: None):
        client = GitHubClient()
        client.request = AsyncMock(side_effect=mock_client)
        repo = await client.update_repo(owner="bob", repo="old", description="new desc")
        assert repo.description == "new desc"

@pytest.mark.asyncio
async def test_delete_repo_requires_confirm(mock_client):
    with patch.object(GitHubClient, "__init__", lambda self, token=None: None):
        client = GitHubClient()
        client.request = AsyncMock(side_effect=mock_client)
        with pytest.raises(ValueError):
            await client.delete_repo(owner="bob", repo="old", confirm=False)
        # Confirmed deletion should not raise
        await client.delete_repo(owner="bob", repo="old", confirm=True)
