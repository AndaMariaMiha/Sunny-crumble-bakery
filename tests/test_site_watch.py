from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

from scripts import report_watch_findings, site_watch


SITE_URL = "https://bakery.example/"
FINDINGS = [{
    "category": "uptime",
    "summary": "Homepage returned HTTP 503.",
    "target": SITE_URL,
}]


class SiteWatchTests(unittest.TestCase):
    def test_detects_missing_anchor_and_broken_link(self):
        page = b'<a id="menu" href="#missing">Menu</a><img src="/broken.svg">'

        def fetch(url):
            if url.endswith("/broken.svg"):
                raise HTTPError(url, 404, "Not Found", None, BytesIO())
            return 200, page, SITE_URL

        findings = site_watch.check_site_and_links(SITE_URL, fetch=fetch)

        self.assertEqual(["links", "links"], [finding["category"] for finding in findings])
        self.assertIn("missing anchor", findings[0]["summary"])
        self.assertIn("HTTP 404", findings[1]["summary"])

    def test_does_not_fetch_external_links(self):
        page = b'<a href="https://other.example/private">External</a>'
        requested = []

        def fetch(url):
            requested.append(url)
            return 200, page, SITE_URL

        findings = site_watch.check_site_and_links(SITE_URL, fetch=fetch)

        self.assertEqual([SITE_URL], requested)
        self.assertEqual([], findings)

    def test_blocks_cross_origin_redirects(self):
        handler = site_watch.SameOriginRedirectHandler(
            site_watch.url_origin(site_watch.urlsplit(SITE_URL))
        )

        with self.assertRaises(URLError):
            handler.redirect_request(
                Request(SITE_URL),
                None,
                302,
                "Found",
                {},
                "https://other.example/private",
            )

    def test_reports_link_with_malformed_port_without_crashing(self):
        page = b'<a href="https://other.example:bad/path">Bad port</a>'

        findings = site_watch.check_site_and_links(
            SITE_URL,
            fetch=lambda _url: (200, page, SITE_URL),
        )

        self.assertEqual(1, len(findings))
        self.assertEqual("links", findings[0]["category"])
        self.assertIn("malformed link", findings[0]["summary"])

    def test_reports_homepage_failure(self):
        def fetch(url):
            raise HTTPError(url, 503, "Unavailable", None, BytesIO())

        findings = site_watch.check_site_and_links(SITE_URL, fetch=fetch)

        self.assertEqual(1, len(findings))
        self.assertEqual("uptime", findings[0]["category"])
        self.assertIn("503", findings[0]["summary"])

    def test_warns_when_certificate_is_near_expiry(self):
        def near_expiry(hostname, port):
            self.assertEqual("bakery.example", hostname)
            self.assertEqual(443, port)
            return 12

        findings = site_watch.check_certificate(
            SITE_URL,
            checker=near_expiry,
        )

        self.assertEqual(1, len(findings))
        self.assertEqual("certificate", findings[0]["category"])
        self.assertIn("12 days", findings[0]["summary"])

    def test_converts_pip_audit_vulnerabilities_to_findings(self):
        findings = site_watch.parse_audit_findings({
            "dependencies": [{
                "name": "example-package",
                "version": "1.0",
                "vulns": [{"id": "GHSA-example", "fix_versions": ["1.1"]}],
            }],
        })

        self.assertEqual(1, len(findings))
        self.assertEqual("dependency", findings[0]["category"])
        self.assertIn("GHSA-example", findings[0]["summary"])
        self.assertIn("1.1", findings[0]["summary"])

    @patch("scripts.site_watch.subprocess.run")
    def test_audit_runs_against_declared_requirements(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = json.dumps({"dependencies": []})
        run.return_value.stderr = ""

        findings = site_watch.audit_requirements(Path("project"))

        self.assertEqual([], findings)
        command = run.call_args.args[0]
        self.assertTrue(any(argument.endswith("requirements-test.txt") for argument in command))
        self.assertTrue(any(argument.endswith("requirements-monitor.txt") for argument in command))


class ReportWatchFindingsTests(unittest.TestCase):
    def test_detects_copilot_assignee_with_or_without_bot_suffix(self):
        for login in ("copilot-swe-agent", "copilot-swe-agent[bot]"):
            with self.subTest(login=login):
                self.assertTrue(report_watch_findings.issue_assigned_to_copilot({
                    "assignees": [{"login": login}],
                }))

    def test_clear_monitor_run_closes_existing_issue(self):
        with patch("scripts.report_watch_findings.github_request") as request:
            request.side_effect = [
                [{"number": 8, "title": report_watch_findings.ISSUE_TITLE}],
                {},
            ]
            report_watch_findings.report_findings(
                [],
                "example/repo",
                "",
                "issue-token",
                "",
                repairs_enabled=False,
            )

        self.assertEqual("PATCH", request.call_args_list[1].args[0])
        self.assertEqual({"state": "closed", "state_reason": "completed"}, request.call_args_list[1].args[3])

    def test_kill_switch_keeps_ticketing_but_skips_copilot(self):
        with patch("scripts.report_watch_findings.github_request") as request:
            request.side_effect = [
                [],
                {"number": 8, "html_url": "https://github.com/example/repo/issues/8", "assignees": []},
            ]
            report_watch_findings.report_findings(
                FINDINGS,
                "example/repo",
                "",
                "issue-token",
                "",
                repairs_enabled=False,
            )

        self.assertEqual(2, request.call_count)
        self.assertEqual("POST", request.call_args_list[1].args[0])

    def test_monthly_cap_records_finding_without_assigning_agent(self):
        marker = report_watch_findings.RESERVATION_MARKER.format("2026-03")
        comments_requested = 0

        def api(method, url, *_args):
            nonlocal comments_requested
            self.assertGreaterEqual(len(_args), 1)
            if method == "GET" and "/issues?" in url and "state=open" in url:
                return []
            if method == "POST" and url.endswith("/issues"):
                return {"number": 8, "html_url": "https://github.com/example/repo/issues/8", "assignees": []}
            if method == "GET" and url.endswith("/issues/8/comments?per_page=100&page=1"):
                comments_requested += 1
                return [] if comments_requested == 1 else [{"body": marker} for _ in range(5)]
            if method == "GET" and "/issues?" in url and "state=all" in url:
                return [{"number": 8, "title": report_watch_findings.ISSUE_TITLE}]
            if method == "POST" and url.endswith("/issues/8/comments"):
                return {}
            self.fail(f"Unexpected GitHub request: {method} {url}")

        with patch("scripts.report_watch_findings.github_request", side_effect=api) as request:
            report_watch_findings.report_findings(
                FINDINGS,
                "example/repo",
                "",
                "issue-token",
                "agent-token",
                repairs_enabled=True,
                now=datetime(2026, 3, 10, tzinfo=timezone.utc),
            )

        self.assertFalse(any("/graphql" in call.args[1] for call in request.call_args_list))
        self.assertTrue(any(
            "monthly limit" in (call.args[3] or {}).get("body", "")
            for call in request.call_args_list
            if len(call.args) > 3
        ))

    def test_existing_monthly_reservation_does_not_retry_assignment(self):
        marker = report_watch_findings.RESERVATION_MARKER.format("2026-03")
        with patch("scripts.report_watch_findings.github_request") as request:
            request.side_effect = [
                [{"number": 8, "title": report_watch_findings.ISSUE_TITLE}],
                {"number": 8, "html_url": "https://github.com/example/repo/issues/8", "assignees": []},
                [{"body": marker}],
            ]
            report_watch_findings.report_findings(
                FINDINGS,
                "example/repo",
                "",
                "issue-token",
                "agent-token",
                repairs_enabled=True,
                now=datetime(2026, 3, 10, tzinfo=timezone.utc),
            )

        self.assertFalse(any("/graphql" in call.args[1] for call in request.call_args_list))
        self.assertFalse(any(
            call.args[0] == "POST" and call.args[1].endswith("/comments")
            for call in request.call_args_list
        ))

    def test_new_finding_is_reserved_and_assigned_to_copilot(self):
        repository_data = {
            "data": {
                "repository": {
                    "id": "REPO_ID",
                    "issue": {"id": "ISSUE_ID"},
                    "suggestedActors": {
                        "nodes": [{"login": "copilot-swe-agent", "id": "BOT_ID"}],
                    },
                },
            },
        }
        assignment_data = {
            "data": {
                "addAssigneesToAssignable": {
                    "assignable": {
                        "number": 8,
                        "assignees": {"nodes": [{"login": "copilot-swe-agent[bot]"}]},
                    },
                },
            },
        }

        def api(method, url, *args):
            payload = args[1] if len(args) > 1 else None
            if method == "GET" and "state=open" in url:
                return []
            if method == "POST" and url.endswith("/issues"):
                return {"number": 8, "html_url": "https://github.com/example/repo/issues/8", "assignees": []}
            if method == "GET" and url.endswith("/issues/8/comments?per_page=100&page=1"):
                return []
            if method == "GET" and "state=all" in url:
                return [{"number": 8, "title": report_watch_findings.ISSUE_TITLE}]
            if method == "POST" and url.endswith("/issues/8/comments"):
                return {}
            if method == "POST" and url.endswith("/graphql") and payload["query"].lstrip().startswith("query"):
                return repository_data
            if method == "POST" and url.endswith("/graphql"):
                return assignment_data
            self.fail(f"Unexpected GitHub request: {method} {url}")

        with patch("scripts.report_watch_findings.github_request", side_effect=api) as request:
            report_watch_findings.report_findings(
                FINDINGS,
                "example/repo",
                "",
                "issue-token",
                "agent-token",
                repairs_enabled=True,
                now=datetime(2026, 3, 10, tzinfo=timezone.utc),
            )

        self.assertTrue(any(
            "reservation:2026-03" in str(call.args[3])
            for call in request.call_args_list
            if len(call.args) > 3
        ))
        graphql_calls = [call for call in request.call_args_list if "/graphql" in call.args[1]]
        self.assertEqual(2, len(graphql_calls))
        for call in graphql_calls:
            features = call.args[4]["GraphQL-Features"].split(",")
            self.assertIn("coding_agent_model_selection", features)
            self.assertIn("issues_copilot_assignment_api_support", features)


if __name__ == "__main__":
    unittest.main()
