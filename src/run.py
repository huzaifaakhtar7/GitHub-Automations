import asyncio
import json
import sys
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError

from src.commands import (
    COMMANDS, GROUPS, Command, build_payload, commands_in, confirm_message, execute, field_specs,
    follow_up_for, format_validation_error, get_command, to_jsonable,
)
from src.mcp_server import MCPServer
from src.github_auth import get_token, start_device_flow

HELP_WORDS = ("help", "--help", "-h")


def usage(command: Command) -> str:
    """e.g. "delete_branch <owner> <repo> <name> [confirm=]"."""
    specs = field_specs(command.input_model)
    parts = [command.name] + [f"<{s.name}>" for s in specs if s.required]
    optional = [f"{s.name}=" for s in specs if not s.required]
    if optional:
        parts.append("[" + " ".join(optional) + "]")
    return " ".join(parts)


def print_help(name: Optional[str] = None) -> None:
    """``python main.py help`` lists every command; ``help <command>`` explains its arguments."""
    if name:
        command = get_command(name)
        if command is None:
            print(f"❓ Unknown command: {name}")
            return
        print(f"python main.py {usage(command)}\n\n{command.description}")
        if command.destructive:
            print("Destructive: asks you to type YES unless you pass confirm=true.")
        for spec in field_specs(command.input_model):
            if spec.kind == "list":
                hint = "comma-separated list"
            elif spec.kind == "json":
                hint = "JSON"
            elif spec.choices:
                hint = "/".join(spec.choices)
            else:
                hint = {"bool": "true/false", "int": "number"}.get(spec.kind, "text")
            status = "required" if spec.required else ("optional" if spec.default in (None, "", []) else f"default {spec.default}")
            print(f"  {spec.name:<22} {hint}, {status}. {spec.help}")
        return
    print("Usage: python main.py <command> <required arguments> [key=value ...]")
    print("       python main.py help <command>   (details for one command)")
    print("       python main.py                  (no arguments: start the GUI)")
    for group in GROUPS:
        print(f"\n{group}")
        for command in commands_in(group):
            flag = "  [destructive]" if command.destructive else ""
            print(f"  {usage(command)}{flag}\n      {command.description}")

def parse_kwargs(tokens: List[str]) -> Dict[str, Any]:
    """Collect key=value tokens; the input models convert "true"/"30" to the right type."""
    kwargs: Dict[str, Any] = {}
    for token in tokens:
        if "=" in token:
            key, val = token.split("=", 1)
            kwargs[key] = val
    return kwargs

def _prompt_interactively() -> Optional[Tuple[Command, Dict[str, Any]]]:
    """Ask (in English) for a command and its parameters. Returns None on exit."""
    names = [c.name for c in COMMANDS]
    print("Enter a command (or 'exit' to quit). Available commands:")
    print("  " + ", ".join(names))
    while True:
        cmd = input("Command: ").strip()
        if cmd.lower() in ("exit", "quit"):
            return None
        command = get_command(cmd)
        if command:
            break
        print(f"❓ Unknown command: {cmd}")
    data: Dict[str, Any] = {}
    for spec in field_specs(command.input_model):
        if spec.kind == "bool":
            hint = f"true/false, default {str(spec.default).lower()}"
        elif spec.kind == "json":
            hint = "JSON, optional"
        elif spec.kind == "list":
            hint = "comma-separated" + ("" if spec.required else ", optional")
        elif spec.choices:
            hint = "/".join(spec.choices) + (", optional" if spec.nullable else f", default {spec.default}")
        else:
            hint = "required" if spec.required else ("optional" if spec.default in (None, "") else f"default {spec.default}")
        value = input(f"{spec.label} ({hint}): ").strip()
        if value:
            data[spec.name] = value
    return command, data

def ask(prompt: str) -> str:
    """input() that treats a closed stdin (scripts, scheduled runs) as "no"."""
    try:
        return input(prompt)
    except EOFError:
        return ""


async def offer_follow_up(mcp: MCPServer, command: Command, result: Any) -> None:
    """After an AI draft, offer to run the command that uses it (e.g. create the drafted issue)."""
    follow = follow_up_for(command, result)
    if follow is None:
        return
    follow_command, args = follow
    if ask(f"\n➡️  Run {follow_command.name} with this result? Type YES to confirm: ").strip().upper() != "YES":
        print(f"Nothing else was done. You can run {follow_command.name} yourself later.")
        return
    follow_result = await execute(mcp, follow_command, build_payload(follow_command, args))
    print(json.dumps(to_jsonable(follow_result), indent=2))


async def main_async(argv: Optional[List[str]] = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    # ---------------------------------------------------------------------
    # Interactive mode when no command‑line arguments are supplied.
    # ---------------------------------------------------------------------
    if not argv:
        picked = _prompt_interactively()
        if picked is None:
            return
        command, data = picked
    elif argv[0] in HELP_WORDS:
        print_help(argv[1] if len(argv) > 1 else None)
        return
    else:
        command = get_command(argv[0])
        if command is None:
            print(f"❓ Unknown command: {argv[0]}. Run 'python main.py help' to see all commands.")
            return
        # Only the flags here – "help" could be a real branch or file name
        if any(a in ("--help", "-h") for a in argv[1:]):
            print_help(command.name)
            return
        # Positional tokens (no '=') fill the required fields in order, e.g. "get_repo owner repo"
        positional = [a for a in argv[1:] if "=" not in a]
        data = parse_kwargs(argv[1:])
        required = [s.name for s in field_specs(command.input_model) if s.required]
        if len(positional) > len(required):
            print(f"❌ Too many positional arguments for {command.name} (expected: {' '.join(required) or 'none'})")
            return
        data.update(zip(required, positional))

    try:
        payload = build_payload(command, data)
    except ValidationError as exc:
        print(f"❌ Invalid arguments: {format_validation_error(exc)}")
        return
    if command.destructive and not getattr(payload, "confirm", False):
        ans = input(f"⚠️  {confirm_message(command, payload)}. Type YES to confirm: ")
        if ans.strip().upper() != "YES":
            print("🚫 Cancelled.")
            return
        payload.confirm = True

    # Ensure we have a GitHub token
    if command.local:
        mcp = MCPServer.offline()
    else:
        token = get_token()
        if not token:
            print("🔐  No token – starting OAuth device flow …")
            token = start_device_flow()
        mcp = MCPServer(token=token)
    try:
        result = await execute(mcp, command, payload)
        print(json.dumps(to_jsonable(result), indent=2))
        await offer_follow_up(mcp, command, result)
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
