import unittest

from scripts.check_copilot_review import has_current_review


HEAD_SHA = "a" * 40


def review(state="COMMENTED", commit_id=HEAD_SHA, body="Reviewed the current change."):
    return {
        "user": {"login": "copilot-pull-request-reviewer[bot]"},
        "state": state,
        "commit_id": commit_id,
        "body": body,
    }


class CopilotReviewGateTests(unittest.TestCase):
    def test_accepts_successful_review_of_current_commit(self):
        self.assertTrue(has_current_review([review()], HEAD_SHA))

    def test_rejects_review_of_older_commit(self):
        self.assertFalse(has_current_review([review(commit_id="b" * 40)], HEAD_SHA))

    def test_rejects_quota_failure(self):
        self.assertFalse(
            has_current_review(
                [review(body="Unable to review this pull request due to insufficient remaining quota.")],
                HEAD_SHA,
            )
        )

    def test_rejects_review_edited_to_indicate_failure(self):
        edited_review = review(body="Unable to review this pull request.")
        self.assertFalse(has_current_review([edited_review], HEAD_SHA))

    def test_rejects_dismissed_review(self):
        self.assertFalse(has_current_review([review(state="DISMISSED")], HEAD_SHA))

    def test_rejects_review_from_another_account(self):
        other_review = review()
        other_review["user"]["login"] = "human-reviewer"
        self.assertFalse(has_current_review([other_review], HEAD_SHA))


if __name__ == "__main__":
    unittest.main()
