import json
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github/workflows/agent-review.yml").read_text(encoding="utf-8")
CHECKER_SOURCE = textwrap.dedent(
    WORKFLOW.split("python3 -c '\n", 1)[1]
    .split("\n          ' \"$PR_HEAD_SHA\"", 1)[0]
)

HEAD_SHA = "a" * 40


def run_checker(reviews):
    return subprocess.run(
        [sys.executable, "-c", CHECKER_SOURCE, HEAD_SHA],
        input=json.dumps(reviews),
        capture_output=True,
        check=False,
        text=True,
    )


def review(state="COMMENTED", commit_id=HEAD_SHA, body="Reviewed the current change."):
    return {
        "user": {"login": "copilot-pull-request-reviewer[bot]"},
        "state": state,
        "commit_id": commit_id,
        "body": body,
    }


class CopilotReviewGateTests(unittest.TestCase):
    def test_accepts_successful_review_of_current_commit(self):
        result = run_checker([[review()]])
        self.assertEqual(0, result.returncode, result.stderr)

    def test_rejects_review_of_older_commit(self):
        result = run_checker([[review(commit_id="b" * 40)]])
        self.assertEqual(1, result.returncode)

    def test_rejects_quota_failure(self):
        result = run_checker(
            [[review(body="Unable to review this pull request due to insufficient remaining quota.")]]
        )
        self.assertEqual(1, result.returncode)

    def test_rejects_review_edited_to_indicate_failure(self):
        result = run_checker([[review(body="Unable to review this pull request.")]])
        self.assertEqual(1, result.returncode)

    def test_rejects_dismissed_review(self):
        result = run_checker([[review(state="DISMISSED")]])
        self.assertEqual(1, result.returncode)

    def test_rejects_review_from_another_account(self):
        other_review = review()
        other_review["user"]["login"] = "human-reviewer"
        result = run_checker([[other_review]])
        self.assertEqual(1, result.returncode)


if __name__ == "__main__":
    unittest.main()
