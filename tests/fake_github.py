"""In-memory stand-in for the GitHub REST API, patched over GitHubClient.request."""
import base64
import hashlib
import itertools
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlsplit

from src.github_client import GitHubAPIError

OWNER = "me"


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


class FakeRepo:
    def __init__(self, name: str, description: str = "", private: bool = False):
        self.name, self.description, self.private = name, description, private
        self.default_branch = "main"
        self.files: Dict[str, str] = {}  # path -> content on the default branch
        self.commits = 0
        self.branches: List[str] = []

    def info(self) -> Dict[str, Any]:
        return {
            "name": self.name, "owner": {"login": OWNER}, "description": self.description,
            "private": self.private, "default_branch": self.default_branch,
            "html_url": f"https://github.com/{OWNER}/{self.name}",
        }


class FakeGitHub:
    def __init__(self):
        self.repos: Dict[str, FakeRepo] = {}
        self.calls: List[tuple] = []  # (method, path, json)
        self.put_failures: List[int] = []  # statuses the next PUT /contents calls fail with
        self.blobs: Dict[str, str] = {}
        self.trees: Dict[str, Dict[str, str]] = {}
        self._ids = itertools.count(1)

    # -- setup helpers ---------------------------------------------------
    def add_repo(self, name: str, files: Optional[Dict[str, str]] = None, description: str = "") -> FakeRepo:
        repo = FakeRepo(name, description)
        repo.files.update(files or {})
        repo.commits = 1 if files else 0
        self.repos[name] = repo
        return repo

    def calls_to(self, method: str, fragment: str = "") -> List[tuple]:
        return [c for c in self.calls if c[0] == method and fragment in c[1]]

    # -- request handler -------------------------------------------------
    async def request(self, method: str, url: str, **kwargs) -> Any:
        parts = urlsplit(url)
        path = parts.path
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        query.update(kwargs.get("params") or {})
        body = kwargs.get("json")
        self.calls.append((method, path, body))
        segs = path.strip("/").split("/")

        if method == "POST" and path == "/user/repos":
            if body["name"] in self.repos:
                raise GitHubAPIError(422, "name already exists on this account")
            repo = self.add_repo(body["name"], description=body.get("description") or "")
            repo.private = body.get("private", False)
            if body.get("auto_init"):
                # What GitHub really writes: a one-line title (+ description)
                repo.files["README.md"] = f"# {repo.name}\n" + (f"{repo.description}\n" if repo.description else "")
                repo.commits = 1
            return repo.info()

        if segs[0] != "repos" or len(segs) < 3:
            raise GitHubAPIError(404, f"Not Found: {method} {url}")
        repo = self.repos.get(segs[2])
        if repo is None or segs[1] != OWNER:
            raise GitHubAPIError(404, "Not Found")
        rest = segs[3:]

        if not rest:
            if method == "GET":
                return repo.info()
            if method == "PATCH":
                if "name" in body:
                    self.repos[body["name"]] = self.repos.pop(repo.name)
                    repo.name = body["name"]
                repo.description = body.get("description", repo.description)
                repo.private = body.get("private", repo.private)
                return repo.info()
            if method == "DELETE":
                del self.repos[repo.name]
                return {}

        if rest[0] == "contents":
            file_path = "/".join(rest[1:])
            if method == "GET":
                if file_path not in repo.files:
                    raise GitHubAPIError(404, "Not Found")
                content = repo.files[file_path]
                return {"path": file_path, "sha": _sha(content),
                        "content": base64.b64encode(content.encode()).decode()}
            if method == "PUT":
                if self.put_failures:
                    raise GitHubAPIError(self.put_failures.pop(0), "repository not ready")
                repo.files[file_path] = base64.b64decode(body["content"]).decode("utf-8")
                repo.commits += 1
                return {"content": {"path": file_path}, "commit": {"sha": f"c{repo.commits}"}}

        if rest[:2] == ["git", "trees"] and method == "GET":
            if not repo.commits:
                raise GitHubAPIError(409, "Git Repository is empty.")
            tree = [{"path": p, "type": "blob", "sha": _sha(c), "size": len(c)} for p, c in repo.files.items()]
            for p, c in repo.files.items():
                self.blobs[_sha(c)] = c
            return {"tree": tree}
        if rest[:2] == ["git", "blobs"] and method == "GET":
            return {"content": base64.b64encode(self.blobs[rest[2]].encode()).decode()}
        if rest[:2] == ["git", "ref"] and method == "GET":
            if not repo.commits:
                raise GitHubAPIError(409, "Git Repository is empty.")
            return {"object": {"sha": f"c{repo.commits}"}}
        if rest[:2] == ["git", "commits"] and method == "GET":
            return {"tree": {"sha": "base-tree"}}
        if rest[:2] == ["git", "blobs"] and method == "POST":
            sha = f"blob{next(self._ids)}"
            self.blobs[sha] = body["content"]
            return {"sha": sha}
        if rest[:2] == ["git", "trees"] and method == "POST":
            sha = f"tree{next(self._ids)}"
            self.trees[sha] = {item["path"]: self.blobs[item["sha"]] for item in body["tree"]}
            return {"sha": sha}
        if rest[:2] == ["git", "commits"] and method == "POST":
            self._pending = self.trees[body["tree"]]
            return {"sha": f"commit{next(self._ids)}"}
        if rest[:2] == ["git", "refs"] and method == "PATCH":
            repo.files.update(self._pending)
            repo.commits += 1
            return {}
        if rest[:2] == ["git", "refs"] and method == "POST":
            repo.branches.append(body["ref"])
            return {}
        if rest == ["pulls"] and method == "POST":
            return {"html_url": f"https://github.com/{OWNER}/{repo.name}/pull/1"}
        raise GitHubAPIError(404, f"Not Found: {method} {url}")
