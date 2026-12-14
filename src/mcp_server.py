import os
import asyncio
from typing import List, Optional, Dict, Any

from pydantic import BaseModel

# Import the GitHub client we built earlier
from src.github_client import GitHubClient, RepoInfo
from src.readme_generator import GenerateReadmeInput, GenerateReadmeOutput, ReadmeGenerator

# ------------------------------------------------------------
# MCP tool input models (simplified) – in a real FastMCP
# server these would be generated from the SDK.
# ------------------------------------------------------------
class CreateRepoInput(BaseModel):
    name: str
    description: Optional[str] = ""
    private: bool = False
    auto_init: bool = True

class RepoIdentifier(BaseModel):
    owner: str
    repo: str

class UpdateRepoInput(BaseModel):
    owner: str
    repo: str
    new_name: Optional[str] = None
    description: Optional[str] = None
    private: Optional[bool] = None

class DeleteRepoInput(BaseModel):
    owner: str
    repo: str
    confirm: bool = False

class ListReposInput(BaseModel):
    visibility: str = "all"
    limit: int = 30

class RepoTreeOutput(BaseModel):
    files: List[str]
    directories: List[str]
    default_branch: str

# ------------------------------------------------------------
# MCP Server – a thin async wrapper around GitHubClient
# ------------------------------------------------------------
class MCPServer:
    def __init__(self, token: Optional[str] = None):
        self.token = token or os.getenv("GITHUB_TOKEN")
        if not self.token:
            raise ValueError("GITHUB_TOKEN not set in environment")
        self.client = GitHubClient(self.token)

    async def create_repo(self, payload: CreateRepoInput) -> RepoInfo:
        return await self.client.create_repo(
            name=payload.name,
            description=payload.description,
            private=payload.private,
            auto_init=payload.auto_init,
        )

    async def get_repo(self, payload: RepoIdentifier) -> RepoInfo:
        return await self.client.get_repo(owner=payload.owner, repo=payload.repo)

    async def list_repos(self, payload: ListReposInput) -> List[RepoInfo]:
        repos = await self.client.list_repos(visibility=payload.visibility, per_page=payload.limit)
        # Trim to requested limit
        return repos[: payload.limit]

    async def delete_repo(self, payload: DeleteRepoInput) -> Dict[str, Any]:
        # Wrapper around GitHubClient.delete_repo; always force confirmation.
        await self.client.delete_repo(owner=payload.owner, repo=payload.repo, confirm=True)
        return {"status": "deleted"}


    async def enhance_readme_prompt(self, payload: GenerateReadmeInput) -> str:
        generator = ReadmeGenerator(self.token)
        try:
            return await generator.enhance_prompt(payload)
        finally:
            await generator.close()

    async def generate_and_push_readmes(self, payload: GenerateReadmeInput) -> GenerateReadmeOutput:
        generator = ReadmeGenerator(self.token)
        try:
            return await generator.generate_and_push_readmes(payload)
        finally:
            await generator.close()

    # Placeholder for the tree inspection tool – not fully implemented now
    async def inspect_repo_tree(self, owner: str, repo: str, branch: Optional[str] = None) -> RepoTreeOutput:
        # In a real implementation we would fetch the complete file tree via the GitHub API.
        # For now we return an empty placeholder.
        return RepoTreeOutput(files=[], directories=[], default_branch=branch or "main")

    async def close(self):
        await self.client.close()

# ------------------------------------------------------------
# Example of how FastMCP could expose the above methods.
# The actual server start‑up code is omitted because the unit‑tests
# call the class methods directly.
# ------------------------------------------------------------
