import asyncio
import sys
from typing import Any, Dict, List

from src.mcp_server import MCPServer
from src.github_auth import get_stored_token, start_device_flow

def parse_kwargs(tokens: List[str]) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {}
    for token in tokens:
        if "=" in token:
            key, val = token.split("=", 1)
            # Basic conversion for booleans and numbers
            if val.lower() in {"true", "false"}:
                kwargs[key] = val.lower() == "true"
            else:
                try:
                    kwargs[key] = int(val)
                except ValueError:
                    try:
                        kwargs[key] = float(val)
                    except ValueError:
                        kwargs[key] = val
        else:
            # Positional arguments will be collected later
            pass
    return kwargs

async def main_async() -> None:
    # ---------------------------------------------------------------------
    # Interactive mode when no command‑line arguments are supplied.
    # The user is prompted (in English) for a command and its parameters.
    # Type "exit" or "quit" to stop.
    # ---------------------------------------------------------------------
    if len(sys.argv) < 2:
        print("Enter a command (or 'exit' to quit). Available commands:")
        print("  create_repo, get_repo, list_repos, update_repo, delete_repo, generate_readmes")
        while True:
            cmd = input("Command: ").strip()
            if cmd.lower() in ("exit", "quit"):
                return
            if cmd not in [
                "create_repo",
                "get_repo",
                "list_repos",
                "update_repo",
                "delete_repo",
                "generate_readmes",
            ]:
                print(f"❓ Unknown command: {cmd}")
                continue
            # Gather arguments interactively based on the chosen command
            positional = []
            kwargs = {}
            if cmd == "create_repo":
                name = input("Repository name: ").strip()
                description = input("Description (optional): ").strip()
                private = input("Private? (true/false, default false): ").strip().lower()
                auto_init = input("Auto‑init? (true/false, default true): ").strip().lower()
                positional = [name]
                if description:
                    kwargs["description"] = description
                if private:
                    kwargs["private"] = private
                if auto_init:
                    kwargs["auto_init"] = auto_init
            elif cmd == "get_repo":
                owner = input("Owner: ").strip()
                repo = input("Repo: ").strip()
                positional = [owner, repo]
            elif cmd == "list_repos":
                visibility = input("Visibility (all/public/private, default all): ").strip()
                limit = input("Limit (default 30): ").strip()
                if visibility:
                    kwargs["visibility"] = visibility
                if limit:
                    kwargs["limit"] = limit
            elif cmd == "update_repo":
                owner = input("Owner: ").strip()
                repo = input("Repo: ").strip()
                new_name = input("New name (optional): ").strip()
                description = input("Description (optional): ").strip()
                private = input("Private? (true/false, optional): ").strip().lower()
                positional = [owner, repo]
                if new_name:
                    kwargs["new_name"] = new_name
                if description:
                    kwargs["description"] = description
                if private:
                    kwargs["private"] = private
            elif cmd == "delete_repo":
                owner = input("Owner: ").strip()
                repo = input("Repo: ").strip()
                confirm = input("Confirm deletion? (yes/no, default no): ").strip().lower()
                positional = [owner, repo]
                kwargs["confirm"] = confirm == "yes"
            elif cmd == "generate_readmes":
                owner = input("Owner: ").strip()
                repo = input("Repo: ").strip()
                branch = input("Branch (optional): ").strip()
                overwrite = input("Overwrite existing? (true/false, default false): ").strip().lower()
                pr = input("Create PR? (true/false, default false): ").strip().lower()
                positional = [owner, repo]
                if branch:
                    kwargs["branch"] = branch
                if overwrite:
                    kwargs["overwrite"] = overwrite
                if pr:
                    kwargs["pr"] = pr
            # Break out of the prompt loop – we now have cmd, positional, kwargs
            break
    else:
        cmd = sys.argv[1]
        raw_args = sys.argv[2:]
        # Separate positional tokens (no '=') from key=value tokens
        positional = [a for a in raw_args if "=" not in a]
        kwargs = parse_kwargs(raw_args)

    # Ensure we have a GitHub token
    token = get_stored_token()
    if not token:
        print("🔐  No token – starting OAuth device flow …")
        token = start_device_flow()
    mcp = MCPServer(token=token)

    # Import input models only when needed to avoid circular imports
    from src.mcp_server import (
        CreateRepoInput,
        ListReposInput,
        UpdateRepoInput,
        DeleteRepoInput,
        GenerateReadmeInput,
    )

    try:
        if cmd == "create_repo":
            # Expected: name (positional or kw), description, private, auto_init
            name = positional[0] if positional else kwargs.get("name")
            payload = CreateRepoInput(
                name=name,
                description=kwargs.get("description", ""),
                private=kwargs.get("private", False),
                auto_init=kwargs.get("auto_init", True),
            )
            result = await mcp.create_repo(payload)
            print(result.dict())
            return
        elif cmd == "get_repo":
            owner, repo = positional[:2]
            from src.mcp_server import RepoIdentifier
            payload = RepoIdentifier(owner=owner, repo=repo)
            result = await mcp.get_repo(payload)
            print(result.dict())
            return
        elif cmd == "list_repos":
            payload = ListReposInput(
                visibility=kwargs.get("visibility", "all"),
                limit=int(kwargs.get("limit", 30)),
            )
            result = await mcp.list_repos(payload)
            for item in result:
                print(item.dict())
            return
        elif cmd == "update_repo":
            owner, repo = positional[:2]
            payload = UpdateRepoInput(
                owner=owner,
                repo=repo,
                new_name=kwargs.get("new_name"),
                description=kwargs.get("description"),
                private=kwargs.get("private"),
            )
            result = await mcp.update_repo(payload)
            print(result.dict())
            return
        elif cmd == "delete_repo":
            owner, repo = positional[:2]
            confirm = kwargs.get("confirm", False)
            if not confirm:
                ans = input(f"⚠️  Delete {owner}/{repo}? Type YES to confirm: ")
                if ans.strip().upper() != "YES":
                    print("🚫 Deletion cancelled.")
                    await mcp.close()
                    return
            payload = DeleteRepoInput(owner=owner, repo=repo, confirm=True)
            await mcp.delete_repo(payload)
            print("✅ Repository deleted.")
            return
        elif cmd == "generate_readmes":
            owner, repo = positional[:2]
            payload = GenerateReadmeInput(
                owner=owner,
                repo=repo,
                branch=kwargs.get("branch"),
                overwrite_existing=kwargs.get("overwrite", False),
                create_pr=kwargs.get("pr", False),
            )
            result = await mcp.generate_and_push_readmes(payload)
            print(result)
            return
        else:
            print(f"❓ Unknown command: {cmd}")
            return
    finally:
        await mcp.close()


    cmd = sys.argv[1]
    raw_args = sys.argv[2:]
    # Separate positional tokens (no '=') from key=value tokens
    positional = [a for a in raw_args if "=" not in a]
    kwargs = parse_kwargs(raw_args)

    # Ensure we have a GitHub token
    token = get_stored_token()
    if not token:
        print("🔐  No token – starting OAuth device flow …")
        token = start_device_flow()
    mcp = MCPServer(token=token)

    # Import input models only when needed to avoid circular imports
    from src.mcp_server import (
        CreateRepoInput,
        ListReposInput,
        UpdateRepoInput,
        DeleteRepoInput,
        GenerateReadmeInput,
    )

    try:
        if cmd == "create_repo":
            # Expected: name (positional or kw), description, private, auto_init
            name = positional[0] if positional else kwargs.get("name")
            payload = CreateRepoInput(
                name=name,
                description=kwargs.get("description", ""),
                private=kwargs.get("private", False),
                auto_init=kwargs.get("auto_init", True),
            )
            result = await mcp.create_repo(payload)
            print(result.dict())
            return
        elif cmd == "get_repo":
            owner, repo = positional[:2]
            from src.mcp_server import RepoIdentifier
            payload = RepoIdentifier(owner=owner, repo=repo)
            result = await mcp.get_repo(payload)
            print(result.dict())
            return
        elif cmd == "list_repos":
            payload = ListReposInput(
                visibility=kwargs.get("visibility", "all"),
                limit=int(kwargs.get("limit", 30)),
            )
            result = await mcp.list_repos(payload)
            for item in result:
                print(item.dict())
            return
        elif cmd == "update_repo":
            owner, repo = positional[:2]
            payload = UpdateRepoInput(
                owner=owner,
                repo=repo,
                new_name=kwargs.get("new_name"),
                description=kwargs.get("description"),
                private=kwargs.get("private"),
            )
            result = await mcp.update_repo(payload)
            print(result.dict())
            return
        elif cmd == "delete_repo":
            owner, repo = positional[:2]
            confirm = kwargs.get("confirm", False)
            if not confirm:
                ans = input(f"⚠️  Delete {owner}/{repo}? Type YES to confirm: ")
                if ans.strip().upper() != "YES":
                    print("🚫 Deletion cancelled.")
                    await mcp.close()
                    return
            payload = DeleteRepoInput(owner=owner, repo=repo, confirm=True)
            await mcp.delete_repo(payload)
            print("✅ Repository deleted.")
            return
        elif cmd == "generate_readmes":
            owner, repo = positional[:2]
            payload = GenerateReadmeInput(
                owner=owner,
                repo=repo,
                branch=kwargs.get("branch"),
                overwrite_existing=kwargs.get("overwrite", False),
                create_pr=kwargs.get("pr", False),
            )
            result = await mcp.generate_and_push_readmes(payload)
            print(result)
            return
        else:
            print(f"❓ Unknown command: {cmd}")
            return
    finally:
        await mcp.close()

def main() -> None:
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as exc:
        print(f"❌ Error: {exc}")
        sys.exit(1)

if __name__ == "__main__":
    main()
