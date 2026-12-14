# GitHub Automation Engine

A Python tool for managing your GitHub repositories, from a desktop GUI, the command line, or plain-English commands. It can create, read, update, list and delete repositories, and it can write README files for a repository automatically, either from simple templates or with AI (Groq LLM) that reads the repo's code.

## Features

- **Repository management:** create, get, list, update (rename, description, visibility) and delete repositories.
- **README generator:**
  - **Template mode:** with no prompt, it writes a simple README for each folder that contains code.
  - **AI mode:** with a prompt, a Groq LLM reads the repo's file tree and key files (`package.json`, `pyproject.toml`, `Dockerfile`, and so on) and writes a README for the project. It can also improve your prompt first (**Enhance prompt**) and write a README in every code folder.
  - Commits straight to the branch, or opens a **Pull Request** instead.
  - Leaves existing READMEs alone unless you choose **Overwrite existing**.
  - Never sends files that may hold secrets (`.env`, `*.pem`, `*.key`, `*secret*`, `*credential*` and similar) to the LLM.
- **GitHub login with OAuth device flow:** no need to create a token by hand. The app opens the browser, shows a code, and saves the token to `.env` when you authorize.
- **Safety checks:** deleting a repository always needs an explicit confirmation.
- **Three ways to use it:** a Tkinter desktop GUI, a CLI, and a natural-language agent.

## Requirements

- Python 3.9+ (Tkinter is included with the standard Python installer on Windows)
- A GitHub account
- A [Groq API key](https://console.groq.com/keys), needed only for AI README generation and natural-language commands (the free tier works)

## Installation

```bash
git clone https://github.com/ahmedxali84/GithubAutomation.git
cd GithubAutomation
pip install httpx "pydantic>=2" python-dotenv groq
```

For the tests, also install `pytest`.

## Configuration

Copy `.env.example` to `.env` and fill in your values:

```env
GITHUB_TOKEN=your_github_token_here
GROQ_API_KEY=your_groq_api_key_here
# Optional: defaults to llama-3.3-70b-versatile
GROQ_MODEL=llama-3.3-70b-versatile
```

You can leave `GITHUB_TOKEN` empty: the app starts the GitHub login (device flow) and saves the token for you. In the GUI, you can also type the Groq key into the README form, and the app saves it to `.env`.

> `.env` is listed in `.gitignore`. Never commit it.

## Usage

### 1. Desktop GUI

```bash
python main.py
```

1. Click **LOGIN**. The browser opens and the app shows a code. Paste it into the GitHub page and click Authorize.
2. Pick a command from the **Command** menu: `create_repo`, `get_repo`, `list_repos`, `update_repo`, `delete_repo` or `generate_readmes`.
3. Fill in the parameters and click **Run**. The result appears in the **Output** box.

Each run is logged to `logs/gui.log`.

### 2. Command line

Pass the command and its arguments to `main.py`. Positional arguments come first, and options use `key=value`:

```bash
python main.py create_repo my-new-repo description="My project" private=true
python main.py get_repo <owner> <repo>
python main.py list_repos visibility=public limit=10
python main.py update_repo <owner> <repo> new_name=renamed-repo description="New description"
python main.py delete_repo <owner> <repo>          # asks you to type YES
python main.py generate_readmes <owner> <repo> branch=main overwrite=true pr=true
```

If you run `python -m src.run` with no arguments, it asks for the command and each parameter interactively.

### 3. Plain-English commands (Groq agent)

```bash
python -m src.entry "Create a private repo called pulse-api"
python -m src.entry "List my public repositories"
python -m src.entry "Generate README files for <owner>/<repo>"
```

The agent works in four steps:

1. **Plan:** the LLM turns your sentence into a JSON tool call.
2. **Safety:** destructive actions such as `delete_repo` ask you to confirm.
3. **Execute:** the matching method runs.
4. **Verify:** the agent prints a short summary of the result.

## Project structure

```
.
├── main.py                 # Entry point: GUI with no arguments, CLI with arguments
├── src/
│   ├── gui.py              # Tkinter desktop app
│   ├── run.py              # CLI (arguments or interactive prompts)
│   ├── cli.py              # argparse-based CLI
│   ├── entry.py            # Plain-English entry point
│   ├── agent.py            # Groq agent: plan → safety → execute → verify
│   ├── mcp_server.py       # MCP-style tool layer over the GitHub client
│   ├── github_client.py    # Async GitHub REST API client (httpx)
│   ├── github_auth.py      # OAuth device flow and .env token storage
│   ├── llm.py              # Groq client, model choice and chat helper
│   ├── repo_scanner.py     # Scans the repo tree and finds folders with code
│   └── readme_generator.py # Template and AI README generation, commit or PR
├── tests/                  # pytest tests
├── pyproject.toml
└── .env.example
```

## Running the tests

```bash
python -m pytest
```

## License

MIT
