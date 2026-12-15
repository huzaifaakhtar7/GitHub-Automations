# Changelog

All notable changes to this project. Versions follow [semantic versioning](https://semver.org/).

## 0.4.0 – Releases, tags and GitHub Actions

### Added
- **Tags:** `list_tags`, `create_tag` (lightweight), `delete_tag` (destructive).
- **Releases:** `list_releases`, `get_latest_release`, `create_release` (draft, pre-release, GitHub-generated notes),
  `update_release`, `delete_release` (destructive, optionally with its tag), `upload_release_asset`.
- **AI:** `draft_changelog` groups merged PRs and commits since the last release into Breaking changes, Features,
  Fixes, Docs and Other, writes release notes and offers `create_release`. `suggest_next_version` applies semver
  to the change types.
- **Actions:** `list_workflows`, `list_workflow_runs`, `get_run` (jobs and steps), `trigger_workflow`, `rerun_run`,
  `rerun_failed_jobs`, `cancel_run`, `get_run_logs` (failing step's log tail from the log zip) and the AI
  `explain_failure`.
- `add_workflow` writes a ready-made workflow (`python-ci`, `node-ci`, `lint`, `pages`, `release-on-tag`) from
  `src/templates/workflows/`.
- **Secrets:** `list_repo_secrets` (names only), `set_repo_secret` (sealed-box encryption with PyNaCl),
  `delete_repo_secret` (destructive). Secret values use `SecretStr`, are masked in the GUI and in logs, and are
  never returned.
- **Login:** the device flow asks for the `workflow` scope. A clear "log out and log in again" message appears
  when the token lacks a scope, either checked up front (writing workflow files) or read from GitHub's
  `X-Accepted-OAuth-Scopes` header. New `logout` and `auth_status` commands.
- The client records the token's scopes and the remaining rate limit from every response.

## 0.3.0 – Issues and pull requests

### Added
- **Issues:** `list_issues` (pull requests are filtered out, filters for state, labels and assignee), `get_issue`,
  `create_issue` (labels, assignees, milestone by number or title), `update_issue`, `close_issue`, `reopen_issue`,
  `comment_issue`, `list_issue_comments`, `lock_issue`, `unlock_issue`.
- **Labels:** `list_labels`, `create_label`, `update_label`, `delete_label` (destructive) and `apply_label_set`,
  which creates or updates a standard label set (bug, feature, docs, good first issue, help wanted, question,
  priority: high/medium/low) and changes nothing when run again.
- **Milestones:** `list_milestones`, `create_milestone`, `update_milestone`, `close_milestone`.
- **Pull requests:** `list_prs`, `get_pr` (changed files and review status), `create_pr`, `update_pr`, `close_pr`,
  `reopen_pr`, `merge_pr` (destructive; checks conflicts, failing required checks, drafts and out-of-date branches
  first), `request_reviewers`, `list_reviews`, `create_review`, `comment_pr`.
- **AI:** `draft_issue`, `draft_pr_description` and `review_pr`. They only return a draft. The CLI then asks
  `YES` and the GUI asks in a dialog before the issue, pull request or review is created.
- Commands can name a follow-up command (`draft_issue` → `create_issue`), which every front end offers after the result.
- JSON-typed arguments (e.g. inline review comments) in the registry, CLI help and GUI.

### Changed
- Shared input models moved to `src/common.py`. Each feature area is a module with a mixin of server methods
  (`src/issues.py`, `src/pulls.py`).
- All HTTP clients share one SSL context, so creating a client is fast (the test suite went from about 60 s to 4 s).

## Decisions

Choices made where the specification left room, so they can be revisited:

- **Module layout:** new command groups live in their own modules as mixins of `MCPServer`. `src/mcp_server.py`
  still re-exports the older input models, so existing imports keep working.
- **AI drafts never write.** `draft_issue`, `draft_pr_description` and `review_pr` return a draft. Creating
  something from it is a separate, confirmed step (`follow_up` in the registry).
- **Diff size for the LLM:** at most 24,000 characters in total and 4,000 per file. After that, files are listed
  as one-line summaries (`path (status, +a -d)`). Files that look like secrets (`.env`, `*.pem`, …) are never sent.
- **AI review comments:** findings for files outside the pull request are dropped. If GitHub rejects the inline
  comments (a line outside the diff makes it reject the whole review), the review is posted again with the
  findings in its text.
- **merge_pr:** asks GitHub up to 4 times while it is still computing `mergeable`. It refuses `dirty` (conflicts),
  `blocked` (lists the failing checks when it can), `behind` and draft pull requests with a clear message.
  `delete_branch_after` never deletes the default branch, a protected branch or a branch in a fork.
- **Label preset:** uses `feature` rather than GitHub's default `enhancement`. Existing labels are matched
  case-insensitively and keep their name; only colour and description are updated.
- **update_issue labels/assignees:** an empty value on the CLI (`labels=`) clears them. An empty GUI field keeps them.
- **Milestone due dates** are entered as `YYYY-MM-DD` and sent as midnight UTC.
- **GUI tab order** follows the specification: Repos, README, Branches, Files, Collaborators, then the new groups.
- **logout / auth_status** belong to the Repos group: the specified tab list has no Account tab. The GUI also has
  them as buttons. `logout` is a local command, so it works without a valid login.
- **Scopes:** tokens that report no `X-OAuth-Scopes` (fine-grained tokens) are not blocked up front. GitHub
  decides, and its error is shown.
- **Release assets** are read into memory before upload, so they are limited to 500 MB (GitHub allows 2 GB).
- **Release lookup by tag** also searches the release list, because GitHub's `/releases/tags/{tag}` skips drafts.
- **Changelog range:** from the latest published release (or the newest semver tag when there is none) to the
  default branch, up to GitHub's 250-commit compare limit. A merged PR replaces its merge commit, and commits
  whose title equals a PR title are not listed twice. Merge commits are left out.
- **Version suggestion:** before 1.0.0 a breaking change bumps the minor version (semver §4). A tag that is not
  `vX.Y.Z` / `X.Y.Z` gets no suggestion. With no tag at all the suggestion is `v0.1.0`.
- **get_run_logs** shows the last 80 lines (configurable, at most 8,000 characters) of each failing step. It falls
  back to the job's whole log cut at the last `##[error]` line, and refuses log archives over 50 MB.
- **release-on-tag template** uses the preinstalled `gh` CLI instead of a third-party action.
