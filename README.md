# GitHub Automation Engine

A Python tool for managing your GitHub repositories, from a desktop GUI, the command line, or plain-English commands. It manages repositories, branches, files and collaborators, and it can write README files for a repository automatically, either from simple templates or with AI (Groq LLM) that reads the repo's code.

## Features

- **Repository management:** create (with optional `.gitignore` and license), get, list, update (rename, description, visibility), fork, archive / unarchive, transfer and delete repositories, and set topics.
- **Branches:** list, create, rename, delete, set the default branch, and protect branches (required reviews, status checks, force pushes).
- **Files:** list folders, read, write (create or update), upload from your computer, and delete files, each as a commit.
- **Collaborators:** list, invite with a permission, remove, and manage pending invitations.
- **Issues:** list (without pull requests), create, update, close/reopen, comment, lock; labels (with a standard
  label preset) and milestones. **AI issue drafts** turn a rough description into a structured issue.
- **Pull requests:** list, show (files and review status), create, update, close/reopen, merge (after checking for
  conflicts and failing checks), request reviewers, reviews and comments. **AI** writes PR descriptions from the
  diff and reviews pull requests. You choose whether to post the findings.
- **Releases and tags:** list/create/delete tags, create/update/delete releases, upload assets. **AI release notes**
  group merged PRs and commits since the last release and suggest the next semantic version.
- **GitHub Actions:** list workflows and runs, show jobs and steps, trigger, re-run, cancel, read the failing
  step's log, and **AI failure explanations**. Add ready-made workflows (Python CI, Node CI, lint, Pages,
  release-on-tag) and manage Actions secrets (encrypted locally with the repository's public key).
- **Bulk operations** on many repositories at once (chosen by name, all your repos, or filters for name pattern,
  topic, visibility and language): settings, labels, files (LICENSE, .gitignore, CODE_OF_CONDUCT, workflows),
  READMEs, branch protection and archiving. Each one shows a dry-run preview first, asks before applying, keeps
  going after errors and reports per repository. Plus a **repository report** (CSV and Markdown).
- **Housekeeping jobs:** delete merged branches, label and close stale issues, and a weekly Markdown summary.
  A **scheduler** runs any command daily, weekly or every N hours.
- **A real README for every new repo:** `create_repo` adds a README by default: a template with the description and clone steps, or an AI-written one when you give a README prompt. (See [README behaviour](#readme-behaviour).)
- **README generator for existing repos:**
  - **Template mode:** with no prompt, it writes a root README (description, code folders, clone steps) and a simple README for each folder that contains code.
  - **AI mode:** with a prompt, a Groq LLM reads the repo's file tree and key files (`package.json`, `pyproject.toml`, `Dockerfile`, and so on) and writes a README for the project. It can also improve your prompt first (**Enhance prompt**) and write a README in every code folder.
  - Commits straight to the branch (never force-pushes), or opens a **Pull Request** instead.
  - Leaves existing READMEs alone unless you choose **Overwrite existing**.
  - Never sends files that may hold secrets (`.env`, `*.pem`, `*.key`, `*secret*`, `*credential*` and similar) to the LLM.
- **GitHub login with OAuth device flow:** no need to create a token by hand. The app opens the browser, shows a code, and saves the token to `.env` when you authorize.
- **Safety checks:** destructive commands (`delete_repo`, `archive_repo`, `transfer_repo`, `delete_branch`, `unprotect_branch`, `delete_file`, `remove_collaborator`) always need an explicit confirmation that names the exact repo, branch, file or user. The default branch and protected branches are never deleted.
- **Robust API client:** follows pagination, waits out GitHub rate limits, and retries temporary server errors.
- **Three ways to use it:** a Tkinter desktop GUI, a CLI, and a natural-language agent. All three are built from one command registry (`src/commands.py`).

## Requirements

- Python 3.9+ (Tkinter is included with the standard Python installer on Windows)
- A GitHub account and a GitHub OAuth App (free, see below)
- A [Groq API key](https://console.groq.com/keys), needed only for AI README writing and natural-language commands (the free tier works)

## Installation

```bash
git clone https://github.com/huzaifaakhtar7/GitHub-Automations.git
cd GitHub-Automations
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate
pip install -e ".[dev]"
```

`pip install -r requirements.txt` installs only the runtime dependencies, if you don't need the tests.

## Configuration

Copy `.env.example` to `.env`:

```bash
cp .env.example .env        # Windows: copy .env.example .env
```

```env
GITHUB_TOKEN=
GITHUB_CLIENT_ID=
GROQ_API_KEY=
GROQ_MODEL=openai/gpt-oss-120b
```

| Variable | What to put there |
| --- | --- |
| `GITHUB_TOKEN` | Leave it empty. **LOGIN** (or the device flow on the CLI) fills it in. |
| `GITHUB_CLIENT_ID` | The Client ID of your GitHub OAuth App (next section). Required for login. |
| `GROQ_API_KEY` | Your Groq key. Needed only for AI READMEs and plain-English commands. You can also paste it into the GUI form. |
| `GROQ_MODEL` | Optional. Defaults to `openai/gpt-oss-120b`. |

Values set as real environment variables take priority over `.env`.

> `.env` is listed in `.gitignore`. Never commit it.

### Create a GitHub OAuth App (for login)

1. Open **GitHub → Settings → Developer settings → OAuth Apps** (<https://github.com/settings/developers>) and click **New OAuth App**.
2. Fill in any **Application name**. For **Homepage URL** and **Authorization callback URL** you can use `http://localhost`, since the device flow doesn't use them.
3. Click **Register application**.
4. On the app page, tick **Enable Device Flow** and click **Update application**.
5. Copy the **Client ID** into `.env` as `GITHUB_CLIENT_ID=...`. You don't need a client secret.

On the first login GitHub asks you to approve the scopes `repo`, `delete_repo` and `workflow` (`workflow` is
needed to write files under `.github/workflows`). If you logged in before this scope was added, commands that
need it say so: run `python main.py logout` (or **LOGOUT** in the GUI) and log in again.
`python main.py auth_status` shows your login, the token's scopes and the remaining API rate limit.

## README behaviour

- **New repositories:** `create_repo` always creates the repo empty (`auto_init=false` is sent to GitHub) and then commits **its own** `README.md`, followed by `.gitignore` and `LICENSE` if you chose a template (`gitignore_template=Python`, `license_template=mit`). Template names are checked before the repository is created, so a typo doesn't leave a half-made repo. The README:
  - no README prompt: a template with the name, description and `git clone` steps.
  - with a README prompt: an AI-written README. If the AI call fails (for example, no Groq key), the template is used and the result says why (`readme_note`).
  - If writing the README fails, the repo is still created and the error is reported (`readme_error`).
  - Turn it off with **Add a README** unticked, `--no-readme`, or `readme=false`.
- **Existing repositories** (`generate_readmes`):
  - The root README is always considered, even if the root has no code.
  - GitHub's one-line placeholder README (`# repo-name`, plus at most the description line) counts as missing and gets replaced. A real README is kept unless you choose overwrite.
  - On an **empty** repository (no commits yet) the README is created with the Contents API. A pull request needs an existing base branch, so if you asked for one the README is committed directly and the result includes a `note`.

## Usage

### 1. Desktop GUI

```bash
python main.py
```

1. Click **LOGIN**. The browser opens and the app shows a code. Paste it into the GitHub page and click Authorize.
2. Pick a tab and a command:

   | Tab | Commands |
   | --- | --- |
   | **Repos** | `create_repo`, `get_repo`, `list_repos`, `update_repo`, `delete_repo`, `fork_repo`, `archive_repo`, `unarchive_repo`, `transfer_repo`, `get_topics`, `set_topics`, `list_gitignore_templates`, `list_licenses` |
   | **Branches** | `list_branches`, `create_branch`, `delete_branch`, `rename_branch`, `set_default_branch`, `protect_branch`, `unprotect_branch`, `get_branch_protection` |
   | **Files** | `list_files`, `read_file`, `write_file`, `upload_file`, `delete_file` |
   | **Collaborators** | `list_collaborators`, `add_collaborator`, `remove_collaborator`, `list_invitations`, `cancel_invitation` |
   | **Issues** | `list_issues`, `get_issue`, `create_issue`, `update_issue`, `close_issue`, `reopen_issue`, `comment_issue`, `list_issue_comments`, `lock_issue`, `unlock_issue`, labels, milestones, `draft_issue` |
   | **Pull Requests** | `list_prs`, `get_pr`, `create_pr`, `update_pr`, `close_pr`, `reopen_pr`, `merge_pr`, `request_reviewers`, `list_reviews`, `create_review`, `comment_pr`, `draft_pr_description`, `review_pr` |
   | **Releases** | `list_tags`, `create_tag`, `delete_tag`, `list_releases`, `get_latest_release`, `create_release`, `update_release`, `delete_release`, `upload_release_asset`, `draft_changelog`, `suggest_next_version` |
   | **Actions** | `list_workflows`, `list_workflow_runs`, `get_run`, `trigger_workflow`, `rerun_run`, `rerun_failed_jobs`, `cancel_run`, `get_run_logs`, `explain_failure`, `add_workflow`, `list_repo_secrets`, `set_repo_secret`, `delete_repo_secret` |
   | **Bulk** | `bulk_update_settings`, `bulk_apply_labels`, `bulk_add_file`, `bulk_generate_readmes`, `bulk_protect_branch`, `bulk_archive`, `repo_report` |
   | **Jobs** | `cleanup_merged_branches`, `close_stale_issues`, `weekly_summary`, `schedule_job`, `list_jobs`, `remove_job`, `run_job_now`, `run_due_jobs`, `install_windows_task` |
   | **README** | `generate_readmes` |

3. Fill in the form and click **Run**. Each form is built from the command's input model: text fields, checkboxes, number boxes, dropdowns (permission, visibility, and the `.gitignore` / license lists loaded from GitHub), a text editor for `write_file` content, and a **Browse…** button for `upload_file`. Lists such as topics or status checks are comma-separated.
4. Commands run in the background, so the window stays responsive. The result appears in the **Output** box (`read_file` shows the file's text there). The **Activity log** shows what the app is doing.

Destructive commands need the **Confirm** box ticked, then a dialog that names exactly what will happen (for example *Delete branch 'dev' of me/app*).

In `update_repo`, leave **Visibility** empty to keep the repository's current visibility.

Each run is logged to `logs/gui.log`.

### 2. Command line (`key=value`)

Pass the command and its arguments to `main.py` (or the `github-automation` script after `pip install`). Required arguments are positional, everything else is `key=value`:

```bash
python main.py create_repo my-new-repo description="My project" private=true
python main.py create_repo my-new-repo readme_prompt="Explain it is a FastAPI service"
python main.py create_repo my-new-repo readme=false
python main.py get_repo <owner> <repo>
python main.py list_repos visibility=public limit=10
python main.py update_repo <owner> <repo> new_name=renamed-repo description="New description"
python main.py update_repo <owner> <repo> visibility=private
python main.py delete_repo <owner> <repo>          # asks you to type YES
python main.py generate_readmes <owner> <repo> branch=main overwrite=true pr=true
python main.py generate_readmes <owner> <repo> prompt="Add setup steps" folders=false
```

`python main.py help` lists every command with its arguments, and `python main.py help <command>` explains one command. If you run `python main.py` with no arguments it starts the GUI. `python -m src.run` with no arguments asks for the command and each parameter interactively.

Destructive commands ask you to type `YES` unless you pass `confirm=true`.

#### Repos

```bash
python main.py create_repo my-api gitignore_template=Python license_template=mit
python main.py fork_repo <owner> <repo> name=my-fork
python main.py archive_repo <owner> <repo>                  # asks for YES
python main.py transfer_repo <owner> <repo> <new-owner>     # asks for YES
python main.py set_topics <owner> <repo> topics="python,cli,automation"
python main.py list_licenses
```

`set_topics` replaces all topics (`topics=` with nothing removes them). Topics are lower-cased and spaces become hyphens.

#### Branches

```bash
python main.py create_branch <owner> <repo> feature/login from_branch=develop
python main.py protect_branch <owner> <repo> main require_pr_reviews=2 require_status_checks="ci,lint"
python main.py delete_branch <owner> <repo> old-branch      # asks for YES
```

`create_branch` starts from the default branch unless you give `from_branch`. `delete_branch` refuses the default branch and protected branches (run `unprotect_branch` first). `protect_branch` with `require_pr_reviews=0` doesn't require pull requests.

#### Files

```bash
python main.py write_file <owner> <repo> docs/notes.md content="# Notes" message="Add notes" branch=dev
python main.py read_file <owner> <repo> src/app.py
python main.py upload_file <owner> <repo> local_path=./logo.png repo_path=assets/logo.png
python main.py delete_file <owner> <repo> old.txt           # asks for YES
```

`write_file` creates the file or updates it (the current SHA is looked up for you). Without a message the commit is called `Create <path>`, `Update <path>`, `Upload <path>` or `Delete <path>`. `read_file` shows text files up to 1 MB and reports binary or larger files clearly. `upload_file` sends any file up to 25 MB from your computer.

#### Collaborators

```bash
python main.py add_collaborator <owner> <repo> <username> permission=maintain
python main.py list_invitations <owner> <repo>
python main.py cancel_invitation <owner> <repo> username=<username>
python main.py remove_collaborator <owner> <repo> <username>   # asks for YES
```

Permissions are `pull`, `triage`, `push` (default), `maintain` and `admin`. `add_collaborator` sends an invitation. If the user already has access, only the permission changes.

#### Issues, labels and milestones

```bash
python main.py list_issues <owner> <repo> state=all labels=bug assignee=<username>
python main.py create_issue <owner> <repo> "Login fails on Safari" body="Steps…" labels=bug,ui milestone=v1.0
python main.py update_issue <owner> <repo> 12 state=closed labels=bug
python main.py comment_issue <owner> <repo> 12 "Fixed in #15"
python main.py lock_issue <owner> <repo> 12 reason=resolved
python main.py apply_label_set <owner> <repo>                # standard labels, safe to run again
python main.py create_label <owner> <repo> "needs info" color=fbca04
python main.py create_milestone <owner> <repo> v1.0 due_on=2025-06-30
python main.py draft_issue <owner> <repo> "the login button does nothing on my phone"
```

`list_issues` leaves out pull requests (GitHub's issues API mixes them in). `draft_issue` asks the AI for a title,
a structured body (steps to reproduce / expected / actual for bugs, goal / tasks for features) and labels. It
prints the draft, then asks whether to create it (type `YES`).

#### Pull requests

```bash
python main.py create_pr <owner> <repo> "Add login" feature/login base=main draft=true
python main.py get_pr <owner> <repo> 15                      # files changed + review status
python main.py request_reviewers <owner> <repo> 15 reviewers=alice,bob
python main.py create_review <owner> <repo> 15 event=APPROVE body="Looks good"
python main.py merge_pr <owner> <repo> 15 method=squash delete_branch_after=true   # asks for YES
python main.py draft_pr_description <owner> <repo> feature/login                    # then offers create_pr
python main.py review_pr <owner> <repo> 15                                          # then offers to post the review
```

`merge_pr` checks the pull request first. It explains if there are merge conflicts, failing required checks, a
draft or an out-of-date branch, and merges nothing in those cases. `delete_branch_after` never deletes the
default branch, a protected branch or a fork's branch. The AI commands send the diff to Groq, capped in size,
and never send files that look like secrets.

#### Releases and tags

```bash
python main.py create_tag <owner> <repo> v1.2.0 ref=main
python main.py create_release <owner> <repo> v1.2.0 name="Version 1.2" generate_notes=true
python main.py upload_release_asset <owner> <repo> v1.2.0 ./dist/app.zip
python main.py draft_changelog <owner> <repo>                # AI notes since the last release, then offers create_release
python main.py draft_changelog <owner> <repo> from_tag=v1.1.0 use_ai=false
python main.py suggest_next_version <owner> <repo>
python main.py delete_release <owner> <repo> v1.2.0 delete_tag=true                 # asks for YES
```

`draft_changelog` groups merged pull requests and commits since the last release (or `from_tag`) into
Breaking changes, Features, Fixes, Docs and Other, using conventional-commit prefixes (`feat:`, `fix:`, `docs:`)
and labels. It suggests the next version: breaking changes give a major bump (a minor bump before 1.0.0), features
a minor bump, everything else a patch. Without a Groq key, `use_ai=false` gives a plain grouped list.

#### GitHub Actions

```bash
python main.py list_workflow_runs <owner> <repo> status=failure limit=5
python main.py get_run <owner> <repo> <run_id>
python main.py get_run_logs <owner> <repo> <run_id> lines=50
python main.py explain_failure <owner> <repo> <run_id>
python main.py trigger_workflow <owner> <repo> deploy.yml ref=main inputs='{"env": "staging"}'
python main.py rerun_failed_jobs <owner> <repo> <run_id>
python main.py add_workflow <owner> <repo> python-ci        # python-ci, node-ci, lint, pages, release-on-tag
python main.py set_repo_secret <owner> <repo> PYPI_TOKEN value=...
python main.py list_repo_secrets <owner> <repo>              # names only
```

`get_run_logs` downloads the run's log archive and shows the last lines of each failing step (timestamps removed).
`explain_failure` sends those lines to the AI and returns the likely cause and a fix. The workflow templates
live in `src/templates/workflows/`. Secret values are encrypted on your computer with the repository's public
key and are never printed or logged.

#### Bulk operations

Choose the repositories with `repos=a,b,owner/c`, `all_repos=true` (every repository you own, without archived
repositories and forks unless you add `include_archived=true` / `include_forks=true`), or filters such as
`match_name="api-*"`, `match_topic=backend`, `match_visibility=private` and `match_language=Python`.

```bash
python main.py bulk_apply_labels all_repos=true
python main.py bulk_update_settings match_name="api-*" description="API service" has_wiki=false topics=api,python
python main.py bulk_add_file all_repos=true file=license license_template=mit
python main.py bulk_add_file match_language=Python file=workflow workflow_template=python-ci
python main.py bulk_add_file repos=a,b file=custom path=SECURITY.md content="Report issues to ..."
python main.py bulk_generate_readmes match_topic=demo
python main.py bulk_protect_branch all_repos=true require_pr_reviews=1
python main.py bulk_archive match_name="old-*"
python main.py bulk_apply_labels all_repos=true dry_run=true       # preview only, never asks
python main.py repo_report                                          # also writes reports/repo-report-<date>.csv/.md
```

Every bulk command first runs as a **dry run** and prints what would change in each repository. Then it asks
`Type YES to apply`, and applies only to the repositories the preview listed. It keeps going when one
repository fails and reports `changed`, `unchanged`, `skipped` or `error` per repository. In scripts and
scheduled jobs, pass `dry_run=false confirm=true` to apply without the prompt. In the GUI, untick **Dry run** to
get the "Apply?" dialog after the preview. **Cancel** stops between repositories.

#### Housekeeping and scheduled jobs

```bash
python main.py cleanup_merged_branches all_repos=true    # never the default, a protected, or a still-open branch
python main.py close_stale_issues repos=my-app days=60 grace_days=7
python main.py weekly_summary                            # reports/weekly-summary-<date>.md
python main.py schedule_job weekly-report weekly_summary "weekly mon 09:00"
python main.py schedule_job tidy cleanup_merged_branches "daily 03:00" args='{"all_repos": true, "dry_run": false, "confirm": true}'
python main.py list_jobs
python main.py run_job_now weekly-report
python main.py remove_job tidy
python main.py scheduler                                  # runs every job that is due
```

`cleanup_merged_branches` deletes only branches whose pull request was merged. It skips a branch that got new
commits after the merge, has another open pull request, is protected, or is the default branch.
`close_stale_issues` labels issues with no activity for `days` (and comments). Labelled issues that are still
quiet after `grace_days` are closed. Pull requests are never touched.

Schedules are `daily HH:MM`, `weekly mon HH:MM` or `every N hours`, in local time. Jobs are stored in `jobs.json`
(gitignored). A scheduled bulk or housekeeping job only previews unless its arguments contain
`"dry_run": false, "confirm": true`. A destructive command needs `"confirm": true` in its arguments to be
scheduled at all.

**Running the scheduler every hour**

- Windows: `python main.py install_windows_task` creates the Task Scheduler entry `GitHubAutomationScheduler`,
  which runs `python main.py scheduler` hourly. Remove it with `python main.py install_windows_task remove=true`.
- Linux/macOS: the same command prints a cron line instead. Add it with `crontab -e`:
  `0 * * * * cd /path/to/GitHub-Automations && python main.py scheduler >> logs/scheduler.log 2>&1`

The scheduler never starts the browser login. If you are logged out, the job fails with a message in
`logs/scheduler.log`.

### 3. Command line (flags)

```bash
python -m src.cli protect_branch <owner> <repo> main --reviews 2 --checks ci --enforce-admins
python -m src.cli create_repo my-new-repo -d "My project" --private
python -m src.cli create_repo my-new-repo --readme-prompt "Mention Docker"
python -m src.cli create_repo my-new-repo --no-readme
python -m src.cli update_repo <owner> <repo> --visibility public
python -m src.cli delete_repo <owner> <repo> --yes
python -m src.cli generate_readmes <owner> <repo> --prompt "Add setup steps" --no-folders --pr
python -m src.cli --help                     # every command and flag
```

### 4. Plain-English commands (Groq agent)

```bash
python -m src.entry "Create a private repo called pulse-api"
python -m src.entry "List my public repositories"
python -m src.entry "Generate README files for <owner>/<repo>"
python -m src.entry "Protect the main branch of <owner>/<repo> with 2 required reviews"
python -m src.entry "Invite alice to <owner>/<repo> with write access"
# or, after pip install:
github-automation-agent "Make <owner>/<repo> private"
```

If no GitHub token is saved, the agent starts the device-flow login first. It then works in four steps:

1. **Plan:** the LLM turns your sentence into a JSON tool call. The tool list it sees is generated from the command registry.
2. **Safety:** destructive actions such as `delete_repo` or `delete_branch` show exactly what will happen and ask you to type `YES`. The LLM can't confirm them on its own.
3. **Execute:** the arguments are validated with the command's input model and the matching method runs.
4. **Verify:** the agent prints a JSON summary of the result.

## Adding a command

Commands are defined once in `src/commands.py`:

1. Add a pydantic input model. Its field titles and descriptions become the GUI labels, CLI help and agent docs.
2. Add an `async` method to `MCPServer` (`src/mcp_server.py`) that takes the model.
3. Add a `Command(...)` entry to `COMMANDS` with its `group` (the GUI tab). For a destructive command set `destructive=True`, give the model a `confirm` field, and set `confirm=` to a message such as `"Delete branch '{name}' of {owner}/{repo}"`.

The command then appears in the GUI tab, `python main.py help`, both CLIs and the agent.

## Project structure

```
.
├── main.py                 # Entry point: GUI with no arguments, CLI with arguments
├── src/
│   ├── commands.py         # Command registry shared by GUI, CLIs and agent
│   ├── gui.py              # Tkinter desktop app
│   ├── run.py              # key=value CLI (arguments or interactive prompts)
│   ├── cli.py              # argparse-based CLI
│   ├── entry.py            # Plain-English entry point
│   ├── agent.py            # Groq agent: plan → safety → execute → verify
│   ├── mcp_server.py       # Tool layer over the GitHub client (input models + methods)
│   ├── github_client.py    # Async GitHub REST client: errors, retries, rate limits, pagination
│   ├── github_auth.py      # OAuth device flow and .env settings
│   ├── llm.py              # Groq client, model choice and chat helper
│   ├── repo_scanner.py     # Scans the repo tree and finds folders with code
│   └── readme_generator.py # Template and AI README generation, commit or PR
├── tests/                  # pytest tests (in-memory fake GitHub, no network)
├── pyproject.toml
├── requirements.txt
└── .env.example
```

## Running the tests

```bash
python -m pytest
```

The tests use an in-memory fake GitHub and a stubbed LLM. They never call the real APIs and never read your `.env`.

## License

MIT
