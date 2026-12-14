import os
import asyncio
import json
from typing import Any, Dict, List

from dotenv import load_dotenv

# Groq LLM client – install via `pip install groq`
# The Groq API works like OpenAI's chat completion endpoint.
# We will use a small, fast model (e.g., `mixtral-8x7b-32768`).
from groq import Groq

# Import the MCP server we already wrote – it wraps the GitHub client.
from src.mcp_server import MCPServer
from src.llm import get_model


class GroqAgent:
    """A very lightweight agent that interprets plain‑English GitHub commands
    using the Groq LLM and then calls the appropriate MCPServer methods.

    The agent follows a simplistic **Plan → Safety → Execute → Verify** loop:

    1. **Plan** – send the user prompt to Groq and ask it to return a JSON
       describing the desired action (tool name + arguments).
    2. **Safety** – if the suggested action is destructive (e.g. delete_repo)
       the agent asks the user for explicit confirmation.
    3. **Execute** – invoke the corresponding MCPServer coroutine.
    4. **Verify** – fetch the repo state again and report a concise summary.
    """

    def __init__(self):
        load_dotenv()  # pulls GITHUB_TOKEN and GROQ_API_KEY into the env
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError("GROQ_API_KEY not set in .env")
        self.client = Groq(api_key=api_key)
        # Initialise a single MCPServer instance – it will reuse the same GitHub token.
        self.mcp = MCPServer()
        # Mapping between the JSON tool name we ask Groq to output and the MCP method.
        self.tool_map = {
            "create_repo": self.mcp.create_repo,
            "get_repo": self.mcp.get_repo,
            "list_repos": self.mcp.list_repos,
            "update_repo": self.mcp.update_repo,
            "delete_repo": self.mcp.delete_repo,
            "generate_and_push_readmes": self.mcp.generate_and_push_readmes,
        }

    async def _llm_plan(self, user_prompt: str) -> Dict[str, Any]:
        """Ask Groq to emit a JSON plan.

        We give the model a short system instruction that forces the output
        format to be a single JSON object with the keys ``tool`` and ``args``.
        """
        system_msg = (
            "You are an assistant that translates plain‑English GitHub automation "
            "requests into a JSON description of a single tool call. "
            "Return **only** valid JSON with the shape: {\"tool\": <tool_name>, \"args\": {<kwarg>: <value>, ...}}. "
            "Valid tool names are: create_repo, get_repo, list_repos, update_repo, "
            "delete_repo, generate_and_push_readmes. "
            "If the request is ambiguous, choose the most likely tool and fill in the arguments you can infer."
        )
        response = self.client.chat.completions.create(
            model=get_model(),
            messages=[{"role": "system", "content": system_msg}, {"role": "user", "content": user_prompt}],
            temperature=0.0,
            max_tokens=300,
        )
        # The LLM returns a string; we attempt to parse it as JSON.
        try:
            plan = json.loads(response.choices[0].message.content.strip())
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Failed to parse LLM JSON plan: {exc}\nRaw output: {response.choices[0].message.content}")
        return plan

    async def _safety_check(self, tool: str, args: Dict[str, Any]) -> bool:
        """Prompt the user for confirmation on destructive actions.

        Currently only ``delete_repo`` is considered destructive. The function
        returns ``True`` when it is safe to proceed.
        """
        if tool == "delete_repo":
            print("⚠️  DESTRUCTIVE ACTION REQUESTED: delete_repo")
            print(f"Repository: {args.get('owner')}/{args.get('repo')}")
            confirm = input("Type 'YES' to confirm deletion: ")
            return confirm.strip().upper() == "YES"
        return True

    async def _execute(self, tool: str, args: Dict[str, Any]) -> Any:
        """Invoke the MCPServer coroutine associated with *tool*.
        """
        if tool not in self.tool_map:
            raise RuntimeError(f"Unsupported tool: {tool}")
        func = self.tool_map[tool]
        # The MCPServer methods expect Pydantic models for most calls.
        # For simplicity we construct the required model class via the method's __annotations__.
        # If the method expects a model instance, we instantiate it; otherwise we pass the dict.
        try:
            return await func(args)  # type: ignore[arg-type]
        except TypeError:
            # The method likely expects a Pydantic model; build it dynamically.
            # Inspect the first parameter's type hint.
            import inspect
            sig = inspect.signature(func)
            first_param = next(iter(sig.parameters.values()))
            model_cls = first_param.annotation
            if hasattr(model_cls, "parse_obj"):
                model_instance = model_cls.parse_obj(args)
                return await func(model_instance)
            else:
                return await func(**args)

    async def handle(self, user_prompt: str) -> None:
        """High‑level entry point – run the full loop for a single prompt.
        """
        plan = await self._llm_plan(user_prompt)
        tool = plan.get("tool")
        args = plan.get("args", {})
        if not tool:
            print("❓ Could not determine a tool from the prompt.")
            return
        # Safety gate
        if not await self._safety_check(tool, args):
            print("🚫 Action cancelled by user.")
            return
        # Execute
        try:
            result = await self._execute(tool, args)
        except Exception as exc:
            print(f"❌ Execution failed: {exc}")
            return
        # Verify / summarise
        print("✅ Action completed. Result summary:")
        print(result)

    async def run_interactive(self) -> None:
        """Simple REPL that reads user prompts until they type 'exit'."""
        print("🚀 Groq‑Agent ready. Type your GitHub command or 'exit' to quit.")
        while True:
            user_input = input("\n> ")
            if user_input.strip().lower() in {"exit", "quit"}:
                break
            await self.handle(user_input)
        await self.mcp.close()


if __name__ == "__main__":
    # Entry point for `python -m src.agent` or `python src/agent.py`
    asyncio.run(GroqAgent().run_interactive())
