"""In-memory stand-in for the GitHub REST API, patched over GitHubClient.request."""
import base64
import hashlib
import itertools
from typing import Any, Dict, List, Optional, Union
from urllib.parse import parse_qs, unquote, urlsplit

from src.github_client import GitHubAPIError

OWNER = "me"
GITIGNORE_TEMPLATES = {"Node": "node_modules/\n", "Python": "__pycache__/\n*.pyc\n"}
LICENSES = {
    "mit": {"name": "MIT License", "spdx_id": "MIT", "body": "MIT License\n\nCopyright (c) [year] [fullname]\n"},
    "apache-2.0": {"name": "Apache License 2.0", "spdx_id": "Apache-2.0", "body": "Apache License\n"},
}

Content = Union[str, bytes]


def _bytes(content: Content) -> bytes:
    return content.encode("utf-8") if isinstance(content, str) else content


def _sha(content: Content) -> str:
    return hashlib.sha1(_bytes(content)).hexdigest()


class FakeRepo:
    def __init__(self, name: str, description: str = "", private: bool = False):
        self.name, self.description, self.private = name, description, private
        self.default_branch = "main"
        # branch -> {path: content}; ``files`` is the default branch
        self.heads: Dict[str, Dict[str, Content]] = {"main": {}}
        self.commits = 0
        self.branches: List[str] = []  # refs created with POST git/refs
        self.archived = False
        self.topics: List[str] = []
        self.protection: Dict[str, Dict[str, Any]] = {}  # branch -> rules as GitHub returns them
        self.collaborators: Dict[str, str] = {OWNER: "admin"}
        self.invitations: Dict[int, Dict[str, Any]] = {}

    @property
    def files(self) -> Dict[str, Content]:
        return self.heads[self.default_branch]

    def head(self, branch: Optional[str]) -> Dict[str, Content]:
        name = branch or self.default_branch
        if name not in self.heads:
            raise GitHubAPIError(404, f"No commit found for the ref {name}")
        return self.heads[name]

    def head_sha(self, branch: str) -> str:
        # "c<commits>@<branch>" lets POST git/refs find the branch it starts from
        return f"c{self.commits}@{branch}"

    def info(self) -> Dict[str, Any]:
        return {
            "name": self.name, "owner": {"login": OWNER}, "description": self.description,
            "private": self.private, "default_branch": self.default_branch, "archived": self.archived,
            "html_url": f"https://github.com/{OWNER}/{self.name}",
        }

    def branch_info(self, name: str) -> Dict[str, Any]:
        return {"name": name, "commit": {"sha": self.head_sha(name)}, "protected": name in self.protection}


class FakeGitHub:
    def __init__(self):
        self.repos: Dict[str, FakeRepo] = {}
        self.calls: List[tuple] = []  # (method, path, json)
        self.put_failures: List[int] = []  # statuses the next PUT /contents calls fail with
        self.blobs: Dict[str, str] = {}
        self.trees: Dict[str, Dict[str, str]] = {}
        self.max_content = 1024 * 1024  # bigger files come back without content, like GitHub
        self._ids = itertools.count(1)

    # -- setup helpers ---------------------------------------------------
    def add_repo(self, name: str, files: Optional[Dict[str, Content]] = None, description: str = "") -> FakeRepo:
        repo = FakeRepo(name, description)
        repo.files.update(files or {})
        repo.commits = 1 if files else 0
        self.repos[name] = repo
        return repo

    def calls_to(self, method: str, fragment: str = "") -> List[tuple]:
        return [c for c in self.calls if c[0] == method and fragment in c[1]]

    def writes(self) -> List[tuple]:
        return [c for c in self.calls if c[0] != "GET"]

    # -- request handler -------------------------------------------------
    async def request(self, method: str, url: str, **kwargs) -> Any:
        parts = urlsplit(url)
        path = unquote(parts.path)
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

        if method == "GET" and segs[0] == "gitignore":
            if len(segs) == 2:
                return sorted(GITIGNORE_TEMPLATES)
            if segs[2] not in GITIGNORE_TEMPLATES:
                raise GitHubAPIError(404, "Not Found")
            return {"name": segs[2], "source": GITIGNORE_TEMPLATES[segs[2]]}
        if method == "GET" and segs[0] == "licenses":
            if len(segs) == 1:
                return [{"key": k, "name": v["name"], "spdx_id": v["spdx_id"]} for k, v in LICENSES.items()]
            if segs[1] not in LICENSES:
                raise GitHubAPIError(404, "Not Found")
            return {"key": segs[1], **LICENSES[segs[1]]}

        if segs[0] != "repos" or len(segs) < 3:
            raise GitHubAPIError(404, f"Not Found: {method} {url}")
        repo = self.repos.get(segs[2])
        if repo is None or segs[1] != OWNER:
            raise GitHubAPIError(404, "Not Found")
        rest = segs[3:]
        if repo.archived and method != "GET" and not (not rest and method == "PATCH"):
            raise GitHubAPIError(403, "Repository was archived so is read-only.")

        if not rest:
            if method == "GET":
                return repo.info()
            if method == "PATCH":
                if "name" in body:
                    self.repos[body["name"]] = self.repos.pop(repo.name)
                    repo.name = body["name"]
                if "default_branch" in body:
                    if body["default_branch"] not in repo.heads:
                        raise GitHubAPIError(422, "Branch not found")
                    repo.default_branch = body["default_branch"]
                repo.description = body.get("description", repo.description)
                repo.private = body.get("private", repo.private)
                repo.archived = body.get("archived", repo.archived)
                return repo.info()
            if method == "DELETE":
                del self.repos[repo.name]
                return {}

        if rest == ["forks"] and method == "POST":
            name = (body or {}).get("name") or repo.name
            fork = self.add_repo(name, dict(repo.files), repo.description)
            return fork.info()
        if rest == ["transfer"] and method == "POST":
            del self.repos[repo.name]
            return {**repo.info(), "owner": {"login": body["new_owner"]}}
        if rest == ["topics"]:
            if method == "PUT":
                repo.topics = list(body["names"])
            return {"names": repo.topics}

        if rest[0] == "contents":
            return self._contents(repo, method, "/".join(rest[1:]), query, body)
        if rest[0] == "branches":
            return self._branches(repo, method, rest[1:], body)
        if rest[0] == "collaborators":
            return self._collaborators(repo, method, rest[1:], body)
        if rest[0] == "invitations":
            if method == "GET":
                return list(repo.invitations.values())
            if method == "DELETE":
                if int(rest[1]) not in repo.invitations:
                    raise GitHubAPIError(404, "Not Found")
                del repo.invitations[int(rest[1])]
                return {}

        if rest[:2] == ["git", "trees"] and method == "GET":
            if not repo.commits:
                raise GitHubAPIError(409, "Git Repository is empty.")
            tree = [{"path": p, "type": "blob", "sha": _sha(c), "size": len(c)} for p, c in repo.files.items()]
            for p, c in repo.files.items():
                self.blobs[_sha(c)] = c
            return {"tree": tree}
        if rest[:2] == ["git", "blobs"] and method == "GET":
            return {"content": base64.b64encode(_bytes(self.blobs[rest[2]])).decode()}
        if rest[:3] == ["git", "ref", "heads"] and method == "GET":
            if not repo.commits:
                raise GitHubAPIError(409, "Git Repository is empty.")
            branch = "/".join(rest[3:])
            repo.head(branch)
            return {"object": {"sha": repo.head_sha(branch)}}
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
            name = body["ref"].removeprefix("refs/heads/")
            if name in repo.heads:
                raise GitHubAPIError(422, "Reference already exists")
            if "@" in body["sha"]:
                repo.heads[name] = dict(repo.head(body["sha"].split("@", 1)[1]))
            else:  # a commit just made with the Git Data API (README pull requests)
                repo.heads[name] = {**repo.files, **self._pending}
            repo.branches.append(body["ref"])
            return {"ref": body["ref"], "object": {"sha": body["sha"]}}
        if rest[:3] == ["git", "refs", "heads"] and method == "DELETE":
            branch = "/".join(rest[3:])
            if branch == repo.default_branch:
                raise GitHubAPIError(422, "Cannot delete the default branch")
            repo.head(branch)
            del repo.heads[branch]
            return {}
        if rest == ["pulls"] and method == "POST":
            return {"html_url": f"https://github.com/{OWNER}/{repo.name}/pull/1"}
        raise GitHubAPIError(404, f"Not Found: {method} {url}")

    # -- Contents API ----------------------------------------------------
    def _contents(self, repo: FakeRepo, method: str, file_path: str, query: Dict[str, Any], body: Any) -> Any:
        if method == "GET":
            files = repo.head(query.get("ref"))
            if file_path in files:
                content = files[file_path]
                entry = {"type": "file", "path": file_path, "sha": _sha(content), "size": len(_bytes(content))}
                if len(_bytes(content)) > self.max_content:
                    return {**entry, "content": "", "encoding": "none"}
                return {**entry, "content": base64.b64encode(_bytes(content)).decode(), "encoding": "base64"}
            prefix = f"{file_path}/" if file_path else ""
            children: Dict[str, Dict[str, Any]] = {}
            for p, c in files.items():
                if p.startswith(prefix):
                    name, _, deeper = p[len(prefix):].partition("/")
                    child = prefix + name
                    children[child] = {"type": "dir", "path": child, "size": 0} if deeper else \
                        {"type": "file", "path": child, "size": len(_bytes(c))}
            if not children:
                raise GitHubAPIError(404, "Not Found")
            return [children[k] for k in sorted(children)]
        files = repo.head(body.get("branch"))
        current = files.get(file_path)
        if method == "PUT":
            if self.put_failures:
                raise GitHubAPIError(self.put_failures.pop(0), "repository not ready")
            if current is not None and body.get("sha") != _sha(current):
                raise GitHubAPIError(409 if body.get("sha") else 422, "sha does not match / sha wasn't supplied")
            raw = base64.b64decode(body["content"])
            try:
                files[file_path] = raw.decode("utf-8")
            except UnicodeDecodeError:
                files[file_path] = raw
            repo.commits += 1
            return {"content": {"path": file_path}, "commit": {"sha": f"c{repo.commits}"}}
        if method == "DELETE":
            if current is None:
                raise GitHubAPIError(404, "Not Found")
            if body.get("sha") != _sha(current):
                raise GitHubAPIError(409, "sha does not match")
            del files[file_path]
            repo.commits += 1
            return {"content": None, "commit": {"sha": f"c{repo.commits}"}}
        raise GitHubAPIError(404, f"Not Found: {method} contents/{file_path}")

    # -- Branches --------------------------------------------------------
    def _branches(self, repo: FakeRepo, method: str, tail: List[str], body: Any) -> Any:
        if not tail:
            return [repo.branch_info(b) for b in sorted(repo.heads)] if repo.commits else []
        action = tail[-1] if len(tail) > 1 and tail[-1] in ("rename", "protection") else None
        branch = "/".join(tail[:-1] if action else tail)
        repo.head(branch)
        if action is None and method == "GET":
            return repo.branch_info(branch)
        if action == "rename" and method == "POST":
            new = body["new_name"]
            repo.heads[new] = repo.heads.pop(branch)
            if branch in repo.protection:
                repo.protection[new] = repo.protection.pop(branch)
            if repo.default_branch == branch:
                repo.default_branch = new
            return repo.branch_info(new)
        if action == "protection":
            if method == "PUT":
                rules: Dict[str, Any] = {
                    "enforce_admins": {"enabled": body["enforce_admins"]},
                    "allow_force_pushes": {"enabled": body["allow_force_pushes"]},
                }
                if body["required_pull_request_reviews"] is not None:
                    rules["required_pull_request_reviews"] = body["required_pull_request_reviews"]
                if body["required_status_checks"] is not None:
                    rules["required_status_checks"] = body["required_status_checks"]
                repo.protection[branch] = rules
                return rules
            if branch not in repo.protection:
                raise GitHubAPIError(404, '{"message":"Branch not protected"}')
            if method == "GET":
                return repo.protection[branch]
            if method == "DELETE":
                del repo.protection[branch]
                return {}
        raise GitHubAPIError(404, f"Not Found: {method} branches/{'/'.join(tail)}")

    # -- Collaborators ---------------------------------------------------
    def _collaborators(self, repo: FakeRepo, method: str, tail: List[str], body: Any) -> Any:
        if not tail and method == "GET":
            return [{"login": u, "role_name": p} for u, p in repo.collaborators.items()]
        user = tail[0]
        if method == "PUT":
            if user in repo.collaborators:
                repo.collaborators[user] = body["permission"]
                return {}  # 204: already a collaborator
            invitation = next((i for i in repo.invitations.values() if i["invitee"]["login"] == user), None)
            if invitation is None:
                invitation_id = next(self._ids)
                invitation = {"id": invitation_id, "invitee": {"login": user},
                              "html_url": f"https://github.com/{OWNER}/{repo.name}/invitations"}
                repo.invitations[invitation_id] = invitation
            invitation["permissions"] = body["permission"]
            return invitation
        if method == "DELETE":
            repo.collaborators.pop(user, None)
            return {}
        raise GitHubAPIError(404, f"Not Found: {method} collaborators/{user}")
