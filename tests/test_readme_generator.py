import asyncio
from unittest.mock import AsyncMock, patch
import pytest
import pytest_asyncio
from src.readme_generator import ReadmeGenerator, GenerateReadmeInput
from src.repo_scanner import FolderInfo

# Mock folder data for a repo with two meaningful folders
FOLDER1 = FolderInfo(path="/", files=["main.py"], code_files=["main.py"], is_meaningful=True)
FOLDER2 = FolderInfo(path="utils", files=["helpers.py"], code_files=["helpers.py"], is_meaningful=True)

@pytest_asyncio.fixture
async def mock_generator():
    # Mock RepoScanner.inspect_repo_tree to return our folders
    async def mock_inspect(owner, repo, branch=None):
        return [FOLDER1, FOLDER2]
    # Mock GitHubClient.request for various endpoints
    async def mock_request(method, url, **kwargs):
        if method == "GET" and "contents/README.md" in url:
            # Simulate README does not exist (raise error)
            raise RuntimeError("Not found")
        if method == "GET" and url.startswith("/repos/") and "/git/ref/heads/" in url:
            return {"object": {"sha": "base_sha"}}
        if method == "GET" and url.startswith("/repos/") and "/git/commits/" in url:
            return {"tree": {"sha": "tree_sha"}}
        if method == "POST" and url.endswith("/git/blobs"):
            # Return a fake blob sha
            return {"sha": f"blob_{kwargs['json']['content'][:5]}"}
        if method == "POST" and url.endswith("/git/trees"):
            return {"sha": "new_tree_sha"}
        if method == "POST" and url.endswith("/git/commits"):
            return {"sha": "new_commit_sha"}
        if method == "PATCH" and "/git/refs/heads/" in url:
            return {}
        raise RuntimeError(f"Unexpected {method} {url}")
    generator = ReadmeGenerator(token="dummy")
    real_github, real_scanner = generator.github, generator.scanner
    # Replace internal scanner and github with mocked async objects
    generator.scanner = AsyncMock()
    generator.scanner.inspect_repo_tree.side_effect = mock_inspect
    generator.github = AsyncMock()
    generator.github.request.side_effect = mock_request
    yield generator
    await real_github.close()
    await real_scanner.close()

@pytest.mark.asyncio
async def test_generate_and_push_readmes(mock_generator):
    payload = GenerateReadmeInput(owner="test", repo="proj", overwrite_existing=False, create_pr=False)
    result = await mock_generator.generate_and_push_readmes(payload)
    # Expect two README files created: root and utils folder
    expected_paths = {"README.md", "utils/README.md"}
    assert set(result.created_files) == expected_paths
    assert result.pr_url is None

@pytest.mark.asyncio
async def test_readme_paths_use_forward_slashes(mock_generator):
    nested = FolderInfo(path="src/utils", files=["a.py"], code_files=["a.py"], is_meaningful=True)
    mock_generator.scanner.inspect_repo_tree.side_effect = None
    mock_generator.scanner.inspect_repo_tree.return_value = [nested]
    result = await mock_generator.generate_and_push_readmes(GenerateReadmeInput(owner="test", repo="proj", branch="main"))
    assert result.created_files == ["src/utils/README.md"]


AI_TREE = [
    {"path": "package.json", "type": "blob", "sha": "pkg", "size": 50},
    {"path": ".env", "type": "blob", "sha": "envsecret", "size": 20},
    {"path": "app/page.js", "type": "blob", "sha": "page", "size": 30},
    {"path": "node_modules/x/index.js", "type": "blob", "sha": "nm", "size": 10},
]
AI_BLOBS = {
    "pkg": '{"scripts": {"dev": "next dev"}}',
    "envsecret": "API_KEY=supersecret",
    "page": "export default function Page() {}",
}


@pytest_asyncio.fixture
async def ai_generator():
    import base64
    from src.repo_scanner import RepoScanner

    generator = ReadmeGenerator(token="dummy")
    real_github, real_scanner = generator.github, generator.scanner
    read_shas = []

    async def fetch_tree(owner, repo, branch=None):
        return AI_TREE

    async def mock_request(method, url, **kwargs):
        if method == "GET" and "/contents/" in url:
            raise RuntimeError("Not found")
        if method == "GET" and "/git/blobs/" in url:
            sha = url.rsplit("/", 1)[1]
            read_shas.append(sha)
            return {"content": base64.b64encode(AI_BLOBS[sha].encode()).decode()}
        if "/git/ref/heads/" in url:
            return {"object": {"sha": "base_sha"}}
        if method == "GET" and "/git/commits/" in url:
            return {"tree": {"sha": "tree_sha"}}
        if method == "POST" and url.endswith("/git/blobs"):
            generator.pushed[kwargs["json"]["content"][:20]] = kwargs["json"]["content"]
            return {"sha": "blob"}
        if method == "POST" and url.endswith("/git/trees"):
            generator.pushed_paths = [b["path"] for b in kwargs["json"]["tree"]]
            return {"sha": "new_tree_sha"}
        if method == "POST" and url.endswith("/git/commits"):
            return {"sha": "new_commit_sha"}
        if method == "PATCH":
            return {}
        raise RuntimeError(f"Unexpected {method} {url}")

    real_scanner._fetch_tree = fetch_tree
    generator.github = AsyncMock()
    generator.github.request.side_effect = mock_request
    generator.pushed, generator.read_shas = {}, read_shas
    yield generator
    await real_github.close()
    await real_scanner.close()


@pytest.mark.asyncio
async def test_ai_mode_enhances_prompt_and_writes_readmes(ai_generator):
    calls = []

    def fake_chat(system, user, max_tokens=2048, temperature=0.3):
        calls.append(user)
        return "# Generated" if len(calls) > 1 else "ENHANCED BRIEF"

    with patch("src.llm.chat", fake_chat):
        payload = GenerateReadmeInput(owner="test", repo="proj", branch="main", user_prompt="add setup steps")
        payload.user_prompt = await ai_generator.enhance_prompt(payload)
        result = await ai_generator.generate_and_push_readmes(payload)

    assert payload.user_prompt == "ENHANCED BRIEF"
    # Root README is written even though root has no code; app/ gets its own README
    assert set(result.created_files) == {"README.md", "app/README.md"}
    # The model saw the run scripts, the brief and the folder code ...
    assert "next dev" in calls[0] and "add setup steps" in calls[0]
    assert all("ENHANCED BRIEF" in c for c in calls[1:])
    assert any("export default function Page" in c for c in calls[1:])
    # ... but never the .env secret
    assert "envsecret" not in ai_generator.read_shas
    assert not any("supersecret" in c for c in calls)
    assert "# Generated\n" in ai_generator.pushed.values()


def test_strip_code_fence():
    from src.llm import strip_code_fence
    assert strip_code_fence("```markdown\n# Title\nBody\n```") == "# Title\nBody"
    assert strip_code_fence("# Plain") == "# Plain"
