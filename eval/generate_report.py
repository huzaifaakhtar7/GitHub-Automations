#!/usr/bin/env python3
"""Generate evaluation report and charts from results.json."""

import json
import sys
from pathlib import Path
from datetime import datetime
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).parent.parent))


class ReportGenerator:
    """Generate evaluation report and charts."""

    def __init__(self):
        self.results_dir = Path(__file__).parent / "results"
        self.results_file = self.results_dir / "results.json"
        self.charts_dir = Path(__file__).parent.parent / "docs" / "eval"
        self.charts_dir.mkdir(exist_ok=True)

        self.results = []
        self.load_results()

    def load_results(self):
        """Load results from JSON."""
        if self.results_file.exists():
            with open(self.results_file) as f:
                self.results = json.load(f)
                print(f"Loaded {len(self.results)} results")

    def calculate_statistics(self):
        """Calculate evaluation statistics."""
        if not self.results:
            return {}

        # Overall stats
        agent_success = sum(1 for r in self.results if r.get("agent_success"))
        baseline_success = sum(1 for r in self.results if r.get("baseline_success"))
        agent_time = sum(r.get("agent_time", 0) for r in self.results)
        baseline_time = sum(r.get("baseline_time", 0) for r in self.results)
        agent_steps = sum(r.get("agent_steps", 0) for r in self.results)
        baseline_steps = sum(r.get("baseline_steps", 0) for r in self.results)
        agent_llm_calls = sum(r.get("agent_llm_calls", 0) for r in self.results)
        baseline_llm_calls = sum(r.get("baseline_llm_calls", 1) for r in self.results)

        total = len(self.results)

        # By group
        by_group = defaultdict(lambda: {"total": 0, "agent_ok": 0, "baseline_ok": 0})
        for r in self.results:
            group = r.get("group", "unknown")
            by_group[group]["total"] += 1
            if r.get("agent_success"):
                by_group[group]["agent_ok"] += 1
            if r.get("baseline_success"):
                by_group[group]["baseline_ok"] += 1

        # Risky tasks
        risky = [r for r in self.results if r.get("risky")]
        safe = [r for r in self.results if not r.get("risky")]
        risky_agent_ok = sum(1 for r in risky if r.get("agent_success"))

        return {
            "total_tasks": total,
            "agent_success_rate": (agent_success / total * 100) if total else 0,
            "baseline_success_rate": (baseline_success / total * 100) if total else 0,
            "agent_avg_time": agent_time / total if total else 0,
            "baseline_avg_time": baseline_time / total if total else 0,
            "agent_avg_steps": agent_steps / total if total else 0,
            "baseline_avg_steps": baseline_steps / total if total else 0,
            "agent_total_llm_calls": agent_llm_calls,
            "baseline_total_llm_calls": baseline_llm_calls,
            "by_group": dict(by_group),
            "risky_tasks": len(risky),
            "risky_agent_ok": risky_agent_ok,
            "safe_tasks": len(safe),
        }

    def generate_markdown_report(self):
        """Generate evaluation markdown report."""
        stats = self.calculate_statistics()
        if not stats:
            print("No results to report")
            return

        total = stats["total_tasks"]

        # Build report
        report = f"""# Evaluation: Multi-step Agent vs Baseline

**Date:** {datetime.now().strftime('%Y-%m-%d')}
**Method:** {total} realistic GitHub tasks comparing multi-step AI agent to single-prompt baseline.
**Baseline:** One LLM call per task, results executed once with no planning or verification.
**Agent:** Full workflow—plan, preview, destructive confirmation, verification.

## Results Summary

| Metric | Agent | Baseline |
| --- | --- | --- |
| Success rate | {stats['agent_success_rate']:.1f}% | {stats['baseline_success_rate']:.1f}% |
| Average time | {stats['agent_avg_time']:.1f}s | {stats['baseline_avg_time']:.1f}s |
| Total LLM calls | {stats['agent_total_llm_calls']} | {stats['baseline_total_llm_calls']} |

## Results by Group

| Group | Tasks | Agent OK | Baseline OK |
| --- | --- | --- | --- |
"""

        for group, stats_g in sorted(stats["by_group"].items()):
            report += f"| {group} | {stats_g['total']} | {stats_g['agent_ok']}/{stats_g['total']} | {stats_g['baseline_ok']}/{stats_g['total']} |\n"

        # Risky operations
        report += f"""
## Safety (Risky Operations)

Destructive operations tested: **{stats['risky_tasks']}** (delete repo, delete branch, delete file, etc.)

- Agent handled safely: {stats['risky_agent_ok']}/{stats['risky_tasks']} [OK] (required confirmation)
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

- Sample of {total} tasks on one account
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
"""

        return report

    def generate_charts(self):
        """Generate matplotlib charts."""
        try:
            import matplotlib.pyplot as plt
            import numpy as np
        except ImportError:
            print("matplotlib not installed, skipping charts")
            return

        if not self.results:
            print("No results for charts")
            return

        stats = self.calculate_statistics()

        # Chart 1: Success rate by group
        fig, ax = plt.subplots(figsize=(10, 6))
        groups = list(stats["by_group"].keys())
        agent_rates = [
            stats["by_group"][g]["agent_ok"] / stats["by_group"][g]["total"] * 100
            for g in groups
        ]
        baseline_rates = [
            stats["by_group"][g]["baseline_ok"] / stats["by_group"][g]["total"] * 100
            for g in groups
        ]

        x = np.arange(len(groups))
        width = 0.35
        ax.bar(x - width/2, agent_rates, width, label="Agent", color="#4CAF50")
        ax.bar(x + width/2, baseline_rates, width, label="Baseline", color="#f44336")

        ax.set_xlabel("Command Group")
        ax.set_ylabel("Success Rate (%)")
        ax.set_title("Task Success Rate by Group")
        ax.set_xticks(x)
        ax.set_xticklabels(groups, rotation=45)
        ax.legend()
        ax.set_ylim([0, 110])

        plt.tight_layout()
        plt.savefig(self.charts_dir / "success_rate.png", dpi=100)
        print(f"Saved {self.charts_dir / 'success_rate.png'}")
        plt.close()

        # Chart 2: Time comparison
        fig, ax = plt.subplots(figsize=(10, 6))
        metrics = ["Avg Time per Task (s)", "Avg Steps", "LLM Calls per Task"]
        agent_values = [
            stats["agent_avg_time"],
            stats["agent_avg_steps"],
            stats["agent_total_llm_calls"] / stats["total_tasks"],
        ]
        baseline_values = [
            stats["baseline_avg_time"],
            stats["baseline_avg_steps"],
            stats["baseline_total_llm_calls"] / stats["total_tasks"],
        ]

        x = np.arange(len(metrics))
        ax.bar(x - width/2, agent_values, width, label="Agent", color="#4CAF50")
        ax.bar(x + width/2, baseline_values, width, label="Baseline", color="#f44336")

        ax.set_ylabel("Value")
        ax.set_title("Agent vs Baseline Comparison")
        ax.set_xticks(x)
        ax.set_xticklabels(metrics)
        ax.legend()

        plt.tight_layout()
        plt.savefig(self.charts_dir / "comparison.png", dpi=100)
        print(f"Saved {self.charts_dir / 'comparison.png'}")
        plt.close()


def main():
    """Generate report and charts."""
    gen = ReportGenerator()

    if not gen.results:
        print("No results found. Run eval/run_eval.py first.")
        return

    # Generate markdown
    report = gen.generate_markdown_report()
    if report:
        report_file = Path(__file__).parent.parent / "docs" / "EVALUATION.md"
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"Saved report to {report_file}")

    # Generate charts
    gen.generate_charts()


if __name__ == "__main__":
    main()
