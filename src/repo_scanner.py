import os
from typing import List, Dict, Any, Optional
import httpx
from pydantic import BaseModel

from .github_client import GitHubClient

# Simple data structures for scanner output
class FolderInfo(BaseModel):
    path: str
    files: List[str]
    code_files: List[str]
    is_meaningful: bool

CODE_EXTENSIONS = {
    ".py", ".ipynb", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".vue", ".svelte", ".html", ".css", ".scss",
    ".java", ".kt", ".swift", ".dart", ".go", ".rs", ".cpp", ".cc", ".c", ".h", ".hpp", ".cs",
    ".sh", ".ps1", ".rb", ".php", ".sql",
}
NOISE_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build", ".next", ".idea", ".vscode", "assets", "static", "public"}

class RepoScanner:
    """Scans a GitHub repository tree and identifies meaningful folders.

    The scanner uses the GitHub "git/trees" endpoint with `recursive=1` to fetch the full
    file list, then filters out noisy directories and decides if a folder is meaningful
    based on the presence of source code files.
    """

    def __init__(self, token: Optional[str] = None):
        self.client = GitHubClient(token)

    async def _fetch_tree(self, owner: str, repo: str, branch: Optional[str] = None) -> List[Dict[str, Any]]:
        # Resolve default branch if not provided
        if not branch:
            repo_info = await self.client.get_repo(owner, repo)
            branch = repo_info.default_branch
        # GitHub API: GET /repos/{owner}/{repo}/git/trees/{branch}?recursive=1
        url = f"/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
        data = await self.client.request("GET", url)
        return data.get("tree", [])

    def _is_noise_path(self, path: str) -> bool:
        parts = path.split('/')
        return any(part in NOISE_DIRS for part in parts)

    def _has_code(self, filenames: List[str]) -> bool:
        return any(os.path.splitext(f)[1] in CODE_EXTENSIONS for f in filenames)

    async def inspect_repo_tree(self, owner: str, repo: str, branch: Optional[str] = None) -> List[FolderInfo]:
        """Return a list of FolderInfo objects for each directory in the repo.

        The root directory is represented with path="/".
        """
        raw_tree = await self._fetch_tree(owner, repo, branch)
        # Build a mapping folder -> list of files
        folder_map: Dict[str, List[str]] = {}
        for item in raw_tree:
            if item["type"] != "blob":
                continue
            path = item["path"]
            if self._is_noise_path(path):
                continue
            dir_path, filename = os.path.split(path)
            folder = dir_path if dir_path else "/"
            folder_map.setdefault(folder, []).append(filename)
        # Create FolderInfo objects
        folders: List[FolderInfo] = []
        for folder, files in folder_map.items():
            code_files = [f for f in files if os.path.splitext(f)[1] in CODE_EXTENSIONS]
            is_meaningful = bool(code_files)
            folders.append(FolderInfo(path=folder, files=files, code_files=code_files, is_meaningful=is_meaningful))
        # Ensure root is present
        if "/" not in [f.path for f in folders]:
            folders.append(FolderInfo(path="/", files=[], code_files=[], is_meaningful=False))
        return folders

    async def close(self):
        await self.client.close()
