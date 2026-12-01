import argparse
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[1]
CERTIFICATE_WARNING_DAYS = 30
REQUEST_TIMEOUT_SECONDS = 15
MAX_PAGE_BYTES = 2_000_000
USER_AGENT = "SunnyCrumbleWatch/1.0"


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.anchors = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if attributes.get("id"):
            self.anchors.add(attributes["id"])
        if tag == "a" and attributes.get("name"):
            self.anchors.add(attributes["name"])
        for attribute in ("href", "src"):
            value = attributes.get(attribute, "").strip()
            if value:
                self.links.append(value)


def url_origin(parts):
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("URL must have an HTTP(S) origin without user information.")
    port = parts.port
    if port is None:
        port = 443 if parts.scheme == "https" else 80
    return parts.scheme.lower(), parts.hostname.lower(), port


def display_url(url):
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "(invalid URL)"
    if not parts.hostname:
        return "(invalid URL)"
    host = parts.hostname.lower()
    if port and port not in (80, 443):
        host = f"{host}:{port}"
    path = quote(parts.path, safe="/:@-._~")
    return f"{parts.scheme}://{host}{path}"


class SameOriginRedirectHandler(HTTPRedirectHandler):
    def __init__(self, allowed_origin):
        super().__init__()
        self.allowed_origin = allowed_origin

    def redirect_request(self, request, response, code, message, headers, new_url):
        destination = urljoin(request.full_url, new_url)
        try:
            destination_origin = url_origin(urlsplit(destination))
        except ValueError as error:
            raise URLError("Malformed redirect destination.") from error
        if destination_origin != self.allowed_origin:
            raise URLError("Cross-origin redirects are blocked.")
        return super().redirect_request(request, response, code, message, headers, destination)


def fetch_url(url, allowed_origin=None):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    if allowed_origin is None:
        allowed_origin = url_origin(urlsplit(url))
    opener = build_opener(SameOriginRedirectHandler(allowed_origin))
    with opener.open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return response.status, response.read(MAX_PAGE_BYTES + 1), response.geturl()


def check_site_and_links(site_url, fetch=None):
    findings = []
    try:
        parts = urlsplit(site_url)
        site_origin = url_origin(parts)
    except ValueError as error:
        raise ValueError("SITE_URL must be an absolute HTTPS URL with a valid port.") from error
    if parts.scheme != "https":
        raise ValueError("SITE_URL must be an absolute HTTPS URL with a valid port.")
    fetcher = fetch if fetch is not None else lambda url: fetch_url(url, site_origin)

    try:
        status, content, final_url = fetcher(site_url)
    except HTTPError as error:
        return [{
            "category": "uptime",
            "summary": f"Homepage returned HTTP {error.code}.",
            "target": display_url(site_url),
        }]
    except (OSError, URLError, TimeoutError, ssl.SSLError) as error:
        return [{
            "category": "uptime",
            "summary": f"Homepage could not be reached ({type(error).__name__}).",
            "target": display_url(site_url),
        }]

    try:
        if url_origin(urlsplit(final_url)) != site_origin:
            raise ValueError("Homepage resolved outside the approved origin.")
    except ValueError:
        return [{
            "category": "uptime",
            "summary": "Homepage redirected outside the approved site origin.",
            "target": display_url(site_url),
        }]

    if not 200 <= status < 300:
        findings.append({
            "category": "uptime",
            "summary": f"Homepage returned HTTP {status}.",
            "target": display_url(final_url),
        })
        return findings

    if len(content) > MAX_PAGE_BYTES:
        findings.append({
            "category": "links",
            "summary": "Homepage exceeded the monitor's 2 MB parsing limit.",
            "target": display_url(final_url),
        })
        return findings

    parser = LinkParser()
    parser.feed(content.decode("utf-8", errors="replace"))
    page_parts = urlsplit(final_url)
    checked = {urldefrag(final_url)[0]}

    for raw_link in parser.links:
        try:
            target = urljoin(final_url, raw_link)
            target_parts = urlsplit(target)
        except ValueError:
            findings.append({
                "category": "links",
                "summary": "Page contains a malformed link.",
                "target": display_url(final_url),
            })
            continue
        if target_parts.scheme not in {"http", "https"}:
            continue
        try:
            target_origin = url_origin(target_parts)
        except ValueError:
            findings.append({
                "category": "links",
                "summary": "Page contains a malformed link.",
                "target": display_url(final_url),
            })
            continue
        if target_origin != site_origin:
            continue

        if (
            target_origin == url_origin(page_parts)
            and target_parts.path == page_parts.path
            and target_parts.fragment
            and target_parts.fragment not in parser.anchors
        ):
            findings.append({
                "category": "links",
                "summary": f"Page links to missing anchor #{target_parts.fragment}.",
                "target": display_url(target),
            })
            continue

        target_without_fragment = urldefrag(target)[0]
        if target_without_fragment in checked:
            continue
        checked.add(target_without_fragment)
        try:
            link_status, _, resolved_url = fetcher(target_without_fragment)
        except HTTPError as error:
            findings.append({
                "category": "links",
                "summary": f"Link returned HTTP {error.code}.",
                "target": display_url(target_without_fragment),
            })
        except (OSError, URLError, TimeoutError, ssl.SSLError) as error:
            findings.append({
                "category": "links",
                "summary": f"Link could not be reached ({type(error).__name__}).",
                "target": display_url(target_without_fragment),
            })
        else:
            try:
                resolved_origin = url_origin(urlsplit(resolved_url))
            except ValueError:
                findings.append({
                    "category": "links",
                    "summary": "Link resolved to a malformed URL.",
                    "target": display_url(target_without_fragment),
                })
            else:
                if resolved_origin != site_origin:
                    findings.append({
                        "category": "links",
                        "summary": "Link redirected outside the approved site origin.",
                        "target": display_url(target_without_fragment),
                    })
                elif not 200 <= link_status < 400:
                    findings.append({
                        "category": "links",
                        "summary": f"Link returned HTTP {link_status}.",
                        "target": display_url(resolved_url),
                    })

    return findings


def certificate_days_remaining(hostname, port=443, now=None):
    context = ssl.create_default_context()
    with socket.create_connection((hostname, port), timeout=REQUEST_TIMEOUT_SECONDS) as connection:
        with context.wrap_socket(connection, server_hostname=hostname) as tls_connection:
            not_after = tls_connection.getpeercert()["notAfter"]

    expiry_timestamp = ssl.cert_time_to_seconds(not_after)
    current_timestamp = now if now is not None else datetime.now(timezone.utc).timestamp()
    return int((expiry_timestamp - current_timestamp) // 86400)


def check_certificate(site_url, days_threshold=CERTIFICATE_WARNING_DAYS, checker=certificate_days_remaining):
    parts = urlsplit(site_url)
    port = parts.port or 443
    try:
        days_remaining = checker(parts.hostname, port)
    except ssl.SSLCertVerificationError:
        return [{
            "category": "certificate",
            "summary": "TLS certificate validation failed; check its expiry and hostname.",
            "target": display_url(site_url),
        }]
    except (OSError, ssl.SSLError, KeyError, ValueError) as error:
        return [{
            "category": "certificate",
            "summary": f"TLS certificate could not be inspected ({type(error).__name__}).",
            "target": display_url(site_url),
        }]

    if days_remaining <= days_threshold:
        return [{
            "category": "certificate",
            "summary": f"TLS certificate expires in {days_remaining} days; warning threshold is {days_threshold} days.",
            "target": display_url(site_url),
        }]
    return []


def parse_audit_findings(payload):
    findings = []
    dependencies = payload.get("dependencies", [])
    for dependency in dependencies:
        for vulnerability in dependency.get("vulns", []):
            advisory = vulnerability.get("id") or "unknown advisory"
            fix_versions = vulnerability.get("fix_versions") or []
            fix = f"; fixed in {', '.join(fix_versions)}" if fix_versions else "; no fix version listed"
            findings.append({
                "category": "dependency",
                "summary": (
                    f"{dependency.get('name', 'unknown package')} "
                    f"{dependency.get('version', 'unknown version')} has {advisory}{fix}."
                ),
                "target": "requirements-test.txt or requirements-monitor.txt",
            })
    return findings


def audit_requirements(root=ROOT):
    requirements = [root / "requirements-test.txt", root / "requirements-monitor.txt"]
    command = [
        sys.executable,
        "-m",
        "pip_audit",
        "--format",
        "json",
    ]
    for requirement in requirements:
        command.extend(["--requirement", str(requirement)])

    result = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        message = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "no diagnostic"
        raise RuntimeError(f"pip-audit did not return valid JSON ({message}).") from error
    findings = parse_audit_findings(payload)
    if result.returncode not in (0, 1) or (result.returncode == 1 and not findings):
        message = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "no diagnostic"
        raise RuntimeError(f"pip-audit failed ({message}).")
    return findings


def collect_findings(site_url, root=ROOT):
    findings = check_site_and_links(site_url)
    findings.extend(check_certificate(site_url))
    findings.extend(audit_requirements(root))
    return findings


def main():
    parser = argparse.ArgumentParser(description="Check the published bakery site and declared Python dependencies.")
    parser.add_argument("--site-url", default=os.environ.get("SITE_URL"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not args.site_url:
        parser.error("--site-url or SITE_URL is required.")

    findings = collect_findings(args.site_url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(findings, indent=2), encoding="utf-8")
    if findings:
        print(f"Monitor found {len(findings)} issue(s); handing the report to the ticketing step.")
    else:
        print("Uptime, links, certificate, and declared dependency checks are clear.")


if __name__ == "__main__":
    main()
