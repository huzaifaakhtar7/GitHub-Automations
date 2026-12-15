# Changelog

All notable changes to this project. Versions follow [semantic versioning](https://semver.org/).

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
