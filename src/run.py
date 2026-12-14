import asyncio
import json
import sys
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError

from src.commands import COMMANDS, Command, build_payload, execute, field_specs, format_validation_error, get_command, to_jsonable
from src.mcp_server import MCPServer
from src.github_auth import get_token, start_device_flow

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
        elif spec.choices:
            hint = "/".join(spec.choices) + (", optional" if spec.nullable else f", default {spec.default}")
        else:
            hint = "required" if spec.required else ("optional" if spec.default in (None, "") else f"default {spec.default}")
        value = input(f"{spec.label} ({hint}): ").strip()
        if value:
            data[spec.name] = value
    return command, data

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
    else:
        command = get_command(argv[0])
        if command is None:
            print(f"❓ Unknown command: {argv[0]}. Available: {', '.join(c.name for c in COMMANDS)}")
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
        ans = input(f"⚠️  {command.name} cannot be undone. Type YES to confirm: ")
        if ans.strip().upper() != "YES":
            print("🚫 Cancelled.")
            return
        payload.confirm = True

    # Ensure we have a GitHub token
    token = get_token()
    if not token:
        print("🔐  No token – starting OAuth device flow …")
        token = start_device_flow()
    mcp = MCPServer(token=token)
    try:
        result = await execute(mcp, command, payload)
        print(json.dumps(to_jsonable(result), indent=2))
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
