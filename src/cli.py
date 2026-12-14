import argparse
import asyncio
import json
import sys
from typing import Any, Dict

from src.github_auth import get_stored_token, start_device_flow
from src.mcp_server import MCPServer

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="github-automation-cli",
        description="Run a single GitHub automation command via the MCP server.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # create_repo
    cr = subparsers.add_parser("create_repo", help="Create a new repository.")
    cr.add_argument("name", help="Repository name")
    cr.add_argument("-d", "--description", default="", help="Repo description")
    cr.add_argument("-p", "--private", action="store_true", help="Make repo private")
    cr.add_argument("-i", "--auto-init", action="store_true", help="Initialize with README")

    # get_repo
    gr = subparsers.add_parser("get_repo", help="Get repository metadata.")
    gr.add_argument("owner", help="Owner username or org")
    gr.add_argument("repo", help="Repository name")

    # list_repos
    lr = subparsers.add_parser("list_repos", help="List repositories for the authenticated user.")
    lr.add_argument("-v", "--visibility", choices=["all", "public", "private"], default="all")
    lr.add_argument("-l", "--limit", type=int, default=30, help="Maximum number of repos to list")

    # update_repo
    ur = subparsers.add_parser("update_repo", help="Update repository metadata.")
    ur.add_argument("owner", help="Owner username or org")
    ur.add_argument("repo", help="Current repository name")
    ur.add_argument("-n", "--new-name", help="New repository name")
    ur.add_argument("-d", "--description", help="New description")
    ur.add_argument("-p", "--private", type=str, choices=["true", "false"], help="Set privacy (true/false)")

    # delete_repo
    dr = subparsers.add_parser("delete_repo", help="Delete a repository (requires confirmation).")
    dr.add_argument("owner", help="Owner username or org")
    dr.add_argument("repo", help="Repository name")
    dr.add_argument("-y", "--yes", action="store_true", help="Skip interactive confirmation")

    # generate_readmes
    grd = subparsers.add_parser("generate_readmes", help="Generate README.md files for each meaningful folder.")
    grd.add_argument("owner", help="Owner username or org")
    grd.add_argument("repo", help="Repository name")
    grd.add_argument("-b", "--branch", help="Target branch (defaults to default branch)")
    grd.add_argument("-o", "--overwrite", action="store_true", help="Overwrite existing READMEs")
    grd.add_argument("-p", "--pr", action="store_true", help="Create a PR instead of direct commit")

    return parser.parse_args()

async def main_async() -> None:
    args = parse_args()
    # Ensure we have a token – trigger device flow if missing.
    token = get_stored_token()
    if not token:
        print("🔐  No GitHub token found – starting OAuth device flow…")
        token = start_device_flow()
    mcp = MCPServer(token=token)

    # Map CLI commands to MCPServer methods
    if args.command == "create_repo":
        result = await mcp.create_repo(
            name=args.name,
            description=args.description,
            private=args.private,
            auto_init=args.auto_init,
        )
        print(json.dumps(result.dict(), indent=2))

    elif args.command == "get_repo":
        result = await mcp.get_repo(owner=args.owner, repo=args.repo)
        print(json.dumps(result.dict(), indent=2))

    elif args.command == "list_repos":
        repos = await mcp.list_repos(visibility=args.visibility, limit=args.limit)
        print(json.dumps([r.dict() for r in repos], indent=2))

    elif args.command == "update_repo":
        private = None
        if args.private is not None:
            private = args.private.lower() == "true"
        result = await mcp.update_repo(
            owner=args.owner,
            repo=args.repo,
            new_name=args.new_name,
            description=args.description,
            private=private,
        )
        print(json.dumps(result.dict(), indent=2))

    elif args.command == "delete_repo":
        if not args.yes:
            confirm = input(
                f"⚠️  Confirm deletion of {args.owner}/{args.repo}? Type 'YES' to proceed: "
            )
            if confirm.strip().upper() != "YES":
                print("🚫 Deletion cancelled.")
                return
        from src.mcp_server import DeleteRepoInput

        await mcp.delete_repo(DeleteRepoInput(owner=args.owner, repo=args.repo, confirm=True))
        print("✅ Repository deleted.")

    elif args.command == "generate_readmes":
        from src.readme_generator import GenerateReadmeInput

        payload = GenerateReadmeInput(
            owner=args.owner,
            repo=args.repo,
            branch=args.branch,
            overwrite_existing=args.overwrite,
            create_pr=args.pr,
        )
        result = await mcp.generate_and_push_readmes(payload)
        print(json.dumps(result.dict(), indent=2))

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
