from html.parser import HTMLParser
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SiteParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.resources = []
        self.landmarks = set()
        self.buttons = []
        self.inputs = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            self.ids.add(attributes["id"])
        if tag in {"main", "header", "nav", "footer"}:
            self.landmarks.add(tag)
        for attribute in ("src", "href"):
            value = attributes.get(attribute, "")
            if value and not value.startswith(("#", "http:", "https:", "mailto:", "tel:")):
                self.resources.append(value.split("?", 1)[0])
        if tag == "button":
            self.buttons.append(attributes)
        if tag in {"input", "textarea"}:
            self.inputs.append((tag, attributes))


class BakerySiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")
        cls.parser = SiteParser()
        cls.parser.feed(cls.html)

    def test_primary_sections_and_landmarks_exist(self):
        self.assertTrue({"main", "header", "nav", "footer"}.issubset(self.parser.landmarks))
        self.assertTrue({"main", "top", "shop", "custom", "checkout", "delivery", "find-us"}.issubset(self.parser.ids))

    def test_find_us_section_has_verified_visit_details(self):
        section = self.html.split('<section class="visit section-wrap" id="find-us"', 1)[1].split("</section>", 1)[0]
        self.assertIn('aria-labelledby="find-us-title"', section)
        self.assertIn('<h2 id="find-us-title">Find <em>us</em></h2>', section)
        self.assertIn("<address>Calea Sever Bocu 3<br>Timișoara, Timiș</address>", section)
        self.assertIn("Monday, Thursday–Sunday", section)
        self.assertIn('datetime="10:00">10:00</time>–<time datetime="16:00">16:00</time> local time', section)
        self.assertIn("Tuesday and Wednesday", section)
        self.assertIn("Dine-in and takeaway available.", section)
        self.assertIn('<a href="#find-us">Find us</a>', self.html)

    def test_local_styles_scripts_and_images_exist(self):
        missing = [path for path in self.parser.resources if not (ROOT / path).is_file()]
        self.assertEqual([], missing, f"Missing local site resources: {missing}")

    def test_mobile_navigation_has_an_accessible_control(self):
        toggles = [button for button in self.parser.buttons if button.get("aria-controls") == "primary-navigation"]
        self.assertEqual(1, len(toggles))
        self.assertEqual("false", toggles[0].get("aria-expanded"))

    def test_page_has_a_skip_link_and_descriptive_title(self):
        self.assertRegex(self.html, r'<a class="skip-link" href="#main">')
        self.assertRegex(self.html, r"<title>Christmas at Sunny Crumble Bakery</title>")

    def test_christmas_catalog_has_filterable_seasonal_products(self):
        self.assertIn("Gingerbread keepsakes", self.html)
        self.assertIn("Chocolate yule log", self.html)
        self.assertIn("The little merry box", self.html)
        self.assertIn("Winter mince pies", self.html)
        self.assertIn("Iced winter cookies", self.html)
        self.assertIn("Christmas cinnamon rolls", self.html)
        filters = [button.get("data-filter") for button in self.parser.buttons if "data-filter" in button]
        self.assertEqual(["all", "gingerbread", "treats", "cakes", "gifts"], filters)
        self.assertIn('data-add="gingerbread"', self.html)
        self.assertIn('data-add="yule-log"', self.html)
        self.assertIn('data-add="winter-cookies"', self.html)
        self.assertIn('data-add="cinnamon-rolls"', self.html)

    def test_order_request_has_custom_order_and_holiday_date_fields(self):
        inputs = [attributes for tag, attributes in self.parser.inputs if tag == "input"]
        date_fields = [field for field in inputs if field.get("name") == "delivery-date"]
        self.assertEqual(1, len(date_fields))
        self.assertEqual("date", date_fields[0].get("type"))
        self.assertIn('name="custom-request"', self.html)
        self.assertIn('id="basket-total"', self.html)
        self.assertIn("setHolidayDateRange", (ROOT / "script.js").read_text(encoding="utf-8"))
        self.assertIn("No order has been sent", (ROOT / "script.js").read_text(encoding="utf-8"))

    def test_workflows_pin_third_party_actions(self):
        workflows = list((ROOT / ".github" / "workflows").glob("*.yml"))
        self.assertGreaterEqual(len(workflows), 1)
        for workflow in workflows:
            content = workflow.read_text(encoding="utf-8")
            for action_ref in re.findall(r"uses:\s*([^\s]+)", content):
                self.assertRegex(
                    action_ref,
                    r"@(?:[0-9a-f]{40})(?:\s|$)",
                    f"{workflow.name} uses an action without a full commit pin: {action_ref}",
                )
        factory = (ROOT / ".github" / "workflows" / "factory.yml").read_text(encoding="utf-8")
        self.assertRegex(factory, r"zricethezav/gitleaks@sha256:[0-9a-f]{64}")
        self.assertIn("git --redact /repo", factory)

    def test_site_watch_limits_write_token_to_report_job(self):
        workflow = (ROOT / ".github" / "workflows" / "watch-repair.yml").read_text(encoding="utf-8")
        monitor = workflow.split("  monitor:\n", 1)[1].split("\n  report:\n", 1)[0]
        report = workflow.split("  report:\n", 1)[1]

        self.assertIn("permissions:\n      contents: read", monitor)
        self.assertNotIn("issues: write", monitor)
        self.assertNotIn("GH_TOKEN", monitor)
        self.assertIn("needs: monitor", report)
        self.assertIn("issues: write", report)
        self.assertIn("GH_TOKEN: ${{ github.token }}", report)


if __name__ == "__main__":
    unittest.main()
