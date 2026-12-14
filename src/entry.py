import asyncio
import sys
from src.agent import GroqAgent

def print_help():
    help_text = """
Simple GitHub Automation Entry Point

Usage:
  python -m src.entry "<plain English command>"

Examples:
  python -m src.entry "Create a private repo called pulse-api"
  python -m src.entry "Delete repo user/old-test"
  python -m src.entry "Generate README files for user/project"

The script will:
  1. Ensure a GitHub token is available (runs OAuth device flow if missing).
  2. Send the command to the Groq LLM which returns a JSON plan.
  3. Perform a safety check for destructive actions.
  4. Execute the appropriate MCPServer method.
  5. Print a concise JSON summary of the result.
"""
    print(help_text)

async def main_async():
    if len(sys.argv) < 2:
        print_help()
        return
    # Join all arguments to allow spaces without quotes
    user_prompt = " ".join(sys.argv[1:])
    agent = GroqAgent()
    try:
        await agent.handle(user_prompt)
    finally:
        await agent.mcp.close()

def main():
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as exc:
        print(f"❌ Error: {exc}")
        sys.exit(1)

if __name__ == "__main__":
    main()
