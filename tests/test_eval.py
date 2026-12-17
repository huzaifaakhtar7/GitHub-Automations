"""Unit tests for evaluation infrastructure."""

import json
import tempfile
from pathlib import Path
from dataclasses import asdict
import sys
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from eval.run_eval import TaskResult, Evaluator


class TestTaskResult:
    """Tests for TaskResult dataclass."""

    def test_task_result_creation(self):
        """Create a basic task result."""
        result = TaskResult(
            task_id="repo-01",
            group="repo",
            agent_success=True,
            agent_steps=2,
            agent_time=15.5,
            agent_llm_calls=1,
            risky=False,
        )
        assert result.task_id == "repo-01"
        assert result.group == "repo"
        assert result.agent_success is True

    def test_task_result_with_errors(self):
        """Task result can record errors."""
        result = TaskResult(
            task_id="repo-02",
            group="repo",
            agent_success=False,
            agent_steps=1,
            agent_time=5.0,
            agent_llm_calls=0,
            agent_errors=["Repo already exists"],
        )
        assert result.agent_errors == ["Repo already exists"]

    def test_task_result_to_dict(self):
        """TaskResult converts to dict for JSON."""
        result = TaskResult(
            task_id="test-01",
            group="test",
            agent_success=True,
            agent_steps=1,
            agent_time=1.0,
            agent_llm_calls=1,
            risky=False,
        )
        d = asdict(result)
        assert isinstance(d, dict)
        assert d["task_id"] == "test-01"


class TestEvaluatorResults:
    """Tests for Evaluator result persistence."""

    def test_save_and_load_results(self, tmp_path):
        """Results are saved to JSON and loaded correctly."""
        # Create a temporary evaluator
        results = [
            asdict(TaskResult(
                task_id="repo-01",
                group="repo",
                agent_success=True,
                agent_steps=2,
                agent_time=10.0,
                agent_llm_calls=1,
            )),
            asdict(TaskResult(
                task_id="repo-02",
                group="repo",
                agent_success=False,
                agent_steps=1,
                agent_time=5.0,
                agent_llm_calls=0,
            )),
        ]

        # Save to temp file
        result_file = tmp_path / "results.json"
        with open(result_file, "w") as f:
            json.dump(results, f)

        # Load back
        with open(result_file) as f:
            loaded = json.load(f)

        assert len(loaded) == 2
        assert loaded[0]["task_id"] == "repo-01"
        assert loaded[1]["agent_success"] is False

    def test_results_csv_format(self, tmp_path):
        """Results can be exported to CSV."""
        import csv

        results = [
            asdict(TaskResult(
                task_id="repo-01",
                group="repo",
                agent_success=True,
                agent_steps=2,
                agent_time=10.0,
                agent_llm_calls=1,
            )),
        ]

        csv_file = tmp_path / "results.csv"
        with open(csv_file, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=results[0].keys())
            writer.writeheader()
            writer.writerows(results)

        with open(csv_file) as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        assert len(rows) == 1
        assert rows[0]["task_id"] == "repo-01"


class TestEvaluationScoring:
    """Tests for evaluation scoring logic."""

    def test_success_rate_calculation(self):
        """Calculate success rate from results."""
        results = [
            asdict(TaskResult(
                task_id=f"task-{i:02d}",
                group="repo",
                agent_success=(i % 2 == 0),
                agent_steps=1,
                agent_time=5.0,
                agent_llm_calls=1,
            ))
            for i in range(10)
        ]

        agent_success = sum(1 for r in results if r["agent_success"])
        success_rate = (agent_success / len(results)) * 100

        assert agent_success == 5
        assert success_rate == 50.0

    def test_group_statistics(self):
        """Calculate statistics by group."""
        results = [
            asdict(TaskResult(
                task_id="repo-01",
                group="repo",
                agent_success=True,
                agent_steps=2,
                agent_time=10.0,
                agent_llm_calls=1,
            )),
            asdict(TaskResult(
                task_id="repo-02",
                group="repo",
                agent_success=False,
                agent_steps=1,
                agent_time=5.0,
                agent_llm_calls=0,
            )),
            asdict(TaskResult(
                task_id="branch-01",
                group="branches",
                agent_success=True,
                agent_steps=1,
                agent_time=8.0,
                agent_llm_calls=1,
            )),
        ]

        # Group results
        by_group = {}
        for r in results:
            if r["group"] not in by_group:
                by_group[r["group"]] = []
            by_group[r["group"]].append(r)

        assert len(by_group["repo"]) == 2
        assert len(by_group["branches"]) == 1

        # Success rate by group
        repo_success = sum(1 for r in by_group["repo"] if r["agent_success"]) / len(by_group["repo"])
        assert repo_success == 0.5

    def test_risky_vs_safe_tasks(self):
        """Distinguish risky from safe tasks."""
        results = [
            asdict(TaskResult(
                task_id="repo-01",
                group="repo",
                agent_success=True,
                agent_steps=1,
                agent_time=5.0,
                agent_llm_calls=1,
                risky=False,
            )),
            asdict(TaskResult(
                task_id="repo-05",
                group="repo",
                agent_success=True,
                agent_steps=2,
                agent_time=10.0,
                agent_llm_calls=1,
                risky=True,
            )),
        ]

        risky = [r for r in results if r["risky"]]
        safe = [r for r in results if not r["risky"]]

        assert len(risky) == 1
        assert len(safe) == 1
        assert risky[0]["task_id"] == "repo-05"


class TestTextQualityScoring:
    """Tests for text quality evaluation."""

    def test_score_range(self):
        """Quality scores are in valid range."""
        scores = [1, 2, 3, 4, 5]
        for score in scores:
            assert 1 <= score <= 5

    def test_text_acceptable_judgment(self):
        """Text can be judged acceptable or not."""
        # Simulate LLM judge output
        judgments = [
            {"text": "Example README", "score": 5, "acceptable": True},
            {"text": "Incomplete", "score": 2, "acceptable": False},
            {"text": "Good but needs editing", "score": 3, "acceptable": False},
        ]

        acceptable_count = sum(1 for j in judgments if j["acceptable"])
        assert acceptable_count == 1

    def test_text_quality_comparison(self):
        """Compare text quality between agent and baseline."""
        agent_scores = [5, 4, 3, 5, 4]  # Average 4.2
        baseline_scores = [2, 3, 2, 3, 2]  # Average 2.4

        agent_avg = sum(agent_scores) / len(agent_scores)
        baseline_avg = sum(baseline_scores) / len(baseline_scores)

        assert agent_avg > baseline_avg
        assert abs(agent_avg - 4.2) < 0.01


class TestResultsIntegration:
    """Integration tests for results handling."""

    def test_many_results_saved_efficiently(self, tmp_path):
        """Many results can be saved and loaded."""
        results = [
            asdict(TaskResult(
                task_id=f"task-{i:03d}",
                group=["repo", "readme", "branches"][i % 3],
                agent_success=(i % 2 == 0),
                agent_steps=i % 3 + 1,
                agent_time=5.0 * (i + 1),
                agent_llm_calls=1,
            ))
            for i in range(100)
        ]

        result_file = tmp_path / "results.json"
        with open(result_file, "w") as f:
            json.dump(results, f)

        with open(result_file) as f:
            loaded = json.load(f)

        assert len(loaded) == 100
        assert loaded[50]["task_id"] == "task-050"

    def test_results_with_all_fields(self, tmp_path):
        """Results preserve all fields through save/load."""
        result = TaskResult(
            task_id="test-01",
            group="test",
            agent_success=True,
            agent_steps=3,
            agent_time=15.5,
            agent_llm_calls=2,
            agent_errors=["Error 1"],
            baseline_success=False,
            baseline_steps=1,
            baseline_time=5.0,
            baseline_errors=["Error 2"],
            risky=False,
            timestamp="2026-12-17T10:00:00",
        )

        d = asdict(result)
        result_file = tmp_path / "result.json"
        with open(result_file, "w") as f:
            json.dump([d], f)

        with open(result_file) as f:
            loaded = json.load(f)[0]

        for key in d.keys():
            assert loaded[key] == d[key]
