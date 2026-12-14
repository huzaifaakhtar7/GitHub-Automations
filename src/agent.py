import asyncio
import json
import re
from typing import Any, Dict, Optional

from pydantic import ValidationError

from src import llm
from src.commands import (
    Command, build_payload, confirm_message, describe_commands, execute, format_validation_error, get_command, to_jsonable,
)
from src.github_auth import get_token, start_device_flow
from src.mcp_server import MCPServer


def parse_plan(text: str) -> Dict[str, Any]:
    """Parse the LLM's JSON plan, tolerating ``` fences and stray prose around it."""
    text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text.strip())
    try:
        plan = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise RuntimeError(f"Failed to parse LLM JSON plan.\nRaw output: {text}")
        try:
            plan = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Failed to parse LLM JSON plan: {exc}\nRaw output: {text}") from exc
    if not isinstance(plan, dict):
        raise RuntimeError(f"LLM plan is not a JSON object: {text}")
    return plan


class GroqAgent:
    """A very lightweight agent that interprets plain‑English GitHub commands
    using the Groq LLM and then calls the appropriate MCPServer methods.

    The agent follows a simplistic **Plan → Safety → Execute → Verify** loop:

    1. **Plan** – send the user prompt to Groq and ask it to return a JSON
       describing the desired action (tool name + arguments).
    2. **Safety** – if the suggested action is destructive (e.g. delete_repo)
       the agent asks the user for explicit confirmation.
    3. **Execute** – build the command's input model and invoke the MCPServer coroutine.
    4. **Verify** – report a concise summary of the result.
    """

    def __init__(self, token: Optional[str] = None):
        token = token or get_token()
        if not token:
            print("🔐  No GitHub token found – starting OAuth device flow…")
            token = start_device_flow()
        # A single MCPServer instance reuses the same GitHub token.
        self.mcp = MCPServer(token=token)

    @staticmethod
    def system_prompt() -> str:
        # Tool docs come from the command registry, so new commands appear automatically.
        return (
            "You are an assistant that translates plain-English GitHub automation "
            "requests into a JSON description of a single tool call. "
            "Return **only** valid JSON with the shape: {\"tool\": <tool_name>, \"args\": {<arg>: <value>, ...}}. "
            "Use only these tools and arguments:\n"
            f"{describe_commands()}\n"
            "If the request is ambiguous, choose the most likely tool and fill in the arguments you can infer. "
            "Leave out optional arguments the user did not mention. "
            "Never set confirm yourself – destructive tools are confirmed by the user."
        )

    async def _llm_plan(self, user_prompt: str) -> Dict[str, Any]:
        """Ask Groq to emit a JSON plan ({"tool": ..., "args": {...}})."""
        # Room for write_file plans that carry file content
        raw = await asyncio.to_thread(llm.chat, self.system_prompt(), user_prompt, 1500, 0.0)
        return parse_plan(raw)

    async def _safety_check(self, command: Command, args: Dict[str, Any]) -> bool:
        """Prompt the user for confirmation on destructive actions.

        Returns ``True`` when it is safe to proceed.
        """
        if command.destructive:
            print(f"⚠️  DESTRUCTIVE ACTION REQUESTED: {command.name}")
            try:
                print(confirm_message(command, build_payload(command, args)))
            except Exception:
                # Bad arguments are reported after confirmation; show the raw ones here
                print(f"Arguments: {json.dumps(args)}")
            confirm = input("Type 'YES' to confirm: ")
            return confirm.strip().upper() == "YES"
        return True

    async def _execute(self, tool: str, args: Dict[str, Any]) -> Any:
        """Build the tool's input model from *args* and invoke its MCPServer coroutine."""
        command = get_command(tool)
        if command is None:
            raise RuntimeError(f"Unsupported tool: {tool}")
        return await execute(self.mcp, command, build_payload(command, args))

    async def handle(self, user_prompt: str) -> None:
        """High‑level entry point – run the full loop for a single prompt.
        """
        plan = await self._llm_plan(user_prompt)
        tool = plan.get("tool")
        args = dict(plan.get("args") or {})
        command = get_command(tool) if tool else None
        if command is None:
            print(f"❓ Could not determine a tool from the prompt (got {tool!r}).")
            return
        # Safety gate – the LLM can never confirm a destructive action by itself
        args.pop("confirm", None)
        if not await self._safety_check(command, args):
            print("🚫 Action cancelled by user.")
            return
        if command.destructive:
            args["confirm"] = True
        # Execute
        try:
            result = await self._execute(command.name, args)
        except ValidationError as exc:
            print(f"❌ Invalid arguments for {command.name}: {format_validation_error(exc)}")
            return
        except Exception as exc:
            print(f"❌ Execution failed: {exc}")
            return
        # Verify / summarise
        print("✅ Action completed. Result summary:")
        print(json.dumps(to_jsonable(result), indent=2))

    async def run_interactive(self) -> None:
        """Simple REPL that reads user prompts until they type 'exit'."""
        print("🚀 Groq‑Agent ready. Type your GitHub command or 'exit' to quit.")
        try:
            while True:
                user_input = input("\n> ")
                if user_input.strip().lower() in {"exit", "quit"}:
                    break
                await self.handle(user_input)
        finally:
            await self.mcp.close()


if __name__ == "__main__":
    # Entry point for `python -m src.agent` or `python src/agent.py`
    asyncio.run(GroqAgent().run_interactive())
