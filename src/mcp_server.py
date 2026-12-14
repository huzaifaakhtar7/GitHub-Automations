from typing import List, Optional, Dict, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# Import the GitHub client we built earlier
from src.github_auth import get_token
from src.github_client import GitHubClient, RepoInfo
from src.readme_generator import GenerateReadmeInput, GenerateReadmeOutput, ReadmeGenerator

# ------------------------------------------------------------
# MCP tool input models. Titles/descriptions double as GUI labels,
# CLI help and the tool docs the agent sends to the LLM.
# ------------------------------------------------------------
class CreateRepoInput(BaseModel):
    name: str = Field(title="Repository name", description="Name of the new repository")
    description: Optional[str] = Field("", title="Description", description="Short repository description")
    private: bool = Field(False, title="Private", description="Make the repository private")
    # Kept the GitHub name; we write our own README instead of GitHub's one-liner.
    auto_init: bool = Field(True, title="Add a README", description="Add a README.md to the new repository")
    readme_prompt: Optional[str] = Field(
        None, title="README prompt (optional)",
        description="Instructions for an AI-written README (needs GROQ_API_KEY); empty = template README",
        json_schema_extra={"multiline": True},
    )

class CreateRepoOutput(BaseModel):
    repo: RepoInfo
    html_url: Optional[str] = None
    readme: Optional[str] = None
    readme_note: Optional[str] = None
    readme_error: Optional[str] = None

class RepoIdentifier(BaseModel):
    owner: str = Field(title="Owner", description="Owner username or organisation")
    repo: str = Field(title="Repo", description="Repository name")

class UpdateRepoInput(BaseModel):
    owner: str = Field(title="Owner", description="Owner username or organisation")
    repo: str = Field(title="Repo", description="Current repository name")
    new_name: Optional[str] = Field(None, title="New name (optional)", description="New repository name")
    description: Optional[str] = Field(None, title="Description (optional)", description="New description")
    visibility: Optional[Literal["public", "private"]] = Field(
        None, title="Visibility (empty = keep)", description="public or private; leave out to keep the current visibility",
    )

    @model_validator(mode="before")
    @classmethod
    def _legacy_private(cls, data: Any) -> Any:
        # Older callers (and LLM plans) send private=true/false instead of visibility.
        if isinstance(data, dict) and "private" in data:
            data = dict(data)
            private = data.pop("private")
            if isinstance(private, str):
                private = private.strip().lower() if private.strip() else None
                private = None if private is None else private in ("true", "1", "yes")
            if private is not None and not data.get("visibility"):
                data["visibility"] = "private" if private else "public"
        return data

    @field_validator("visibility", mode="before")
    @classmethod
    def _blank_visibility(cls, v: Any) -> Any:
        return (v.strip().lower() or None) if isinstance(v, str) else v

class DeleteRepoInput(BaseModel):
    owner: str = Field(title="Owner", description="Owner username or organisation")
    repo: str = Field(title="Repo", description="Repository name")
    confirm: bool = Field(False, title="Confirm deletion", description="Must be true – the repository is deleted permanently")

class ListReposInput(BaseModel):
    visibility: Literal["all", "public", "private"] = Field("all", title="Visibility", description="Which repositories to list")
    limit: int = Field(30, ge=1, title="Limit", description="Maximum number of repositories to return")

class RepoTreeOutput(BaseModel):
    files: List[str]
    directories: List[str]
    default_branch: str

# ------------------------------------------------------------
# MCP Server – a thin async wrapper around GitHubClient
# ------------------------------------------------------------
class MCPServer:
    def __init__(self, token: Optional[str] = None):
        # Token from the argument, the GITHUB_TOKEN env variable, or .env
        self.token = token or get_token()
        if not self.token:
            raise ValueError("No GitHub token: log in first or set GITHUB_TOKEN in .env")
        self.client = GitHubClient(self.token)

    async def create_repo(self, payload: CreateRepoInput) -> CreateRepoOutput:
        # Never let GitHub auto_init: its README is a one-line "# name" that
        # later counts as "already exists". We write a real one instead.
        repo = await self.client.create_repo(
            name=payload.name,
            description=payload.description or "",
            private=payload.private,
            auto_init=False,
        )
        output = CreateRepoOutput(repo=repo, html_url=repo.html_url)
        if not payload.auto_init:
            return output
        generator = ReadmeGenerator(client=self.client)
        try:
            output.readme, output.readme_note = await generator.write_new_repo_readme(
                repo.owner, repo.name, payload.description, payload.readme_prompt,
            )
        except Exception as exc:
            # The repo exists already – report the README problem instead of failing the whole call
            output.readme_error = str(exc) or type(exc).__name__
        finally:
            await generator.close()
        return output

    async def get_repo(self, payload: RepoIdentifier) -> RepoInfo:
        return await self.client.get_repo(owner=payload.owner, repo=payload.repo)

    async def list_repos(self, payload: ListReposInput) -> List[RepoInfo]:
        return await self.client.list_repos(visibility=payload.visibility, limit=payload.limit)

    async def update_repo(self, payload: UpdateRepoInput) -> RepoInfo:
        private = None if payload.visibility is None else payload.visibility == "private"
        return await self.client.update_repo(
            owner=payload.owner,
            repo=payload.repo,
            new_name=payload.new_name,
            description=payload.description,
            private=private,
        )

    async def delete_repo(self, payload: DeleteRepoInput) -> Dict[str, Any]:
        # GitHubClient.delete_repo refuses unless the caller confirmed.
        await self.client.delete_repo(owner=payload.owner, repo=payload.repo, confirm=payload.confirm)
        return {"status": "deleted", "repo": f"{payload.owner}/{payload.repo}"}

    async def enhance_readme_prompt(self, payload: GenerateReadmeInput) -> str:
        generator = ReadmeGenerator(client=self.client)
        try:
            return await generator.enhance_prompt(payload)
        finally:
            await generator.close()

    async def generate_and_push_readmes(self, payload: GenerateReadmeInput) -> GenerateReadmeOutput:
        generator = ReadmeGenerator(client=self.client)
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
