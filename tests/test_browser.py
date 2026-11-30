from datetime import date, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import unittest

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


class BakeryBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = partial(SimpleHTTPRequestHandler, directory=str(ROOT))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join()

    def setUp(self):
        self.page = self.browser.new_page()
        self.page.goto(self.base_url)

    def tearDown(self):
        self.page.close()

    def test_basket_add_remove_and_subtotal(self):
        self.page.locator('[data-add="gingerbread"]').click()
        self.page.locator('[data-add="yule-log"]').click()

        self.assertEqual(["2", "2"], self.page.locator(".cart-count").all_text_contents())
        self.assertEqual("£40", self.page.locator("#basket-total").text_content())
        self.assertEqual(2, self.page.locator(".basket-item").count())

        self.page.locator('[data-remove="gingerbread"]').click()
        self.assertEqual(["1", "1"], self.page.locator(".cart-count").all_text_contents())
        self.assertEqual("£28", self.page.locator("#basket-total").text_content())
        self.assertEqual(1, self.page.locator(".basket-item").count())

    def test_product_filter_updates_visibility_and_accessible_state(self):
        cakes_filter = self.page.get_by_role("button", name="Cakes", exact=True)
        cakes_filter.click()

        self.assertEqual("true", cakes_filter.get_attribute("aria-pressed"))
        self.assertEqual(1, self.page.locator(".product-card:visible").count())
        self.assertEqual("yule-log", self.page.locator(".product-card:visible").get_attribute("data-product"))

    def test_order_request_includes_basket_date_and_disclaimer(self):
        delivery_date = self.page.locator("#delivery-date")
        delivery_date.fill(delivery_date.get_attribute("min"))
        self.page.get_by_label("Your name").fill("Alex Baker")
        self.page.get_by_label("Email address").fill("alex@example.com")
        self.page.locator('[data-add="cinnamon-rolls"]').click()
        self.page.get_by_role("button", name="Prepare my order request").click()

        status = self.page.locator("#form-status").text_content()
        self.assertIn("Order request for Alex Baker", status)
        self.assertIn("Christmas cinnamon rolls × 1", status)
        self.assertIn("£14", status)
        self.assertIn("No order has been sent", status)

    def test_out_of_range_delivery_date_is_rejected(self):
        delivery_date = self.page.locator("#delivery-date")
        maximum = date.fromisoformat(delivery_date.get_attribute("max"))
        delivery_date.fill((maximum + timedelta(days=1)).isoformat())
        self.page.get_by_label("Your name").fill("Alex Baker")
        self.page.get_by_label("Email address").fill("alex@example.com")
        self.page.get_by_label("Custom bake or gift note (optional)").fill("A birthday cake")

        self.assertTrue(delivery_date.evaluate("(input) => input.validity.rangeOverflow"))
        self.page.get_by_role("button", name="Prepare my order request").click()

        status = self.page.locator("#form-status").text_content()
        self.assertEqual("", status)
        self.assertNotIn("Order request for", status)

    def test_custom_request_can_be_prepared_without_basket_items(self):
        delivery_date = self.page.locator("#delivery-date")
        delivery_date.fill(delivery_date.get_attribute("min"))
        self.page.get_by_label("Your name").fill("Alex Baker")
        self.page.get_by_label("Email address").fill("alex@example.com")
        self.page.get_by_label("Custom bake or gift note (optional)").fill("A birthday cake")
        self.page.get_by_role("button", name="Prepare my order request").click()

        status = self.page.locator("#form-status").text_content()
        self.assertIn("Custom request: A birthday cake", status)
        self.assertNotIn("Subtotal:", status)

    def test_empty_request_is_rejected(self):
        delivery_date = self.page.locator("#delivery-date")
        delivery_date.fill(delivery_date.get_attribute("min"))
        self.page.get_by_label("Your name").fill("Alex Baker")
        self.page.get_by_label("Email address").fill("alex@example.com")
        self.page.get_by_role("button", name="Prepare my order request").click()

        self.assertIn(
            "Add a treat to your basket or tell us about your custom bake request first.",
            self.page.locator("#form-status").text_content(),
        )

    def test_holiday_date_picker_has_a_valid_christmas_window(self):
        delivery_date = self.page.locator("#delivery-date")
        minimum = date.fromisoformat(delivery_date.get_attribute("min"))
        maximum = date.fromisoformat(delivery_date.get_attribute("max"))

        self.assertLessEqual(minimum, maximum)
        self.assertEqual(12, minimum.month)
        self.assertEqual(minimum.year, maximum.year)
        self.assertEqual(date(minimum.year, 12, 24), maximum)
        self.assertGreaterEqual(minimum.day, 1)
        self.assertLessEqual(minimum.day, 24)


if __name__ == "__main__":
    unittest.main()
