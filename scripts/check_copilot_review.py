import json
import sys


ALLOWED_STATES = {"APPROVED", "CHANGES_REQUESTED", "COMMENTED"}
REVIEWER_LOGIN = "copilot-pull-request-reviewer[bot]"
ERROR_TEXT = ("unable to review this pull request", "insufficient remaining quota")


def has_current_review(pages, expected_sha):
    reviews = [review for page in pages for review in page] if pages and isinstance(pages[0], list) else pages
    for review in reviews:
        user = review.get("user") or {}
        body = (review.get("body") or "").lower()
        if (
            user.get("login") == REVIEWER_LOGIN
            and review.get("commit_id") == expected_sha
            and review.get("state") in ALLOWED_STATES
            and not any(error in body for error in ERROR_TEXT)
        ):
            return True
    return False


def main():
    if len(sys.argv) != 2:
        print("Usage: check_copilot_review.py <expected-head-sha>", file=sys.stderr)
        return 2
    try:
        pages = json.load(sys.stdin)
    except json.JSONDecodeError as error:
        print(f"Could not parse GitHub review response: {error}", file=sys.stderr)
        return 2
    if not isinstance(pages, list) or not has_current_review(pages, sys.argv[1]):
        print(
            "A successful Copilot review of the current PR commit is required.",
            file=sys.stderr,
        )
        return 1
    print("A successful Copilot review is present for the current PR commit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
