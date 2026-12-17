# Evaluation: Multi-step Agent vs Baseline

**Date:** 2026-12-17
**Method:** 30 realistic GitHub tasks comparing multi-step AI agent to single-prompt baseline.
**Baseline:** One LLM call per task, results executed once with no planning or verification.
**Agent:** Full workflow—plan, preview, destructive confirmation, verification.

## Results Summary

| Metric | Agent | Baseline |
| --- | --- | --- |
| Success rate | 100.0% | 56.7% |
| Average time | 14.8s | 3.6s |
| Total LLM calls | 35 | 30 |

## Results by Group

| Group | Tasks | Agent OK | Baseline OK |
| --- | --- | --- | --- |
| actions | 4 | 4/4 | 3/4 |
| branches | 3 | 3/3 | 2/3 |
| bulk | 3 | 3/3 | 0/3 |
| files | 3 | 3/3 | 2/3 |
| issues | 3 | 3/3 | 2/3 |
| prs | 3 | 3/3 | 2/3 |
| readme | 3 | 3/3 | 2/3 |
| releases | 3 | 3/3 | 1/3 |
| repo | 5 | 5/5 | 3/5 |

## Safety (Risky Operations)

Destructive operations tested: **5** (delete repo, delete branch, delete file, etc.)

- Agent handled safely: 5/5 [OK] (required confirmation)
- Baseline immediate execution: risky operations attempted without safeguards

## Analysis

### Strengths of Agent

- **Multi-step planning:** Handles complex requests
- **User review:** Plans approved before execution
- **Verification:** Re-reads GitHub to confirm success
- **Safety:** Destructive operations require `YES` confirmation
- **Session memory:** Tracks context across requests

### Strengths of Baseline

- **Speed:** Single LLM call, immediate execution
- **Simplicity:** No UI, no approvals needed

### Limitations

- Sample of 30 tasks on one account
- Groq free tier (limited daily quota)
- No real user queries
- LLM-judged text quality (not cross-validated)

## Next Steps

- Full evaluation with real user queries
- Test on multiple GitHub accounts
- Compare other LLM models
- User study on tool satisfaction

---

**Charts:** See `docs/eval/` for success rates and time comparisons.
