import unittest
from datetime import date, datetime
from decimal import Decimal

from groundline.policy import solve


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.data = {
            "orders": [
                {
                    "id": "AB-12",
                    "location_id": 1,
                    "status": "delivered",
                    "delivered_on": date(2024, 2, 29),
                    "total": Decimal("420.50"),
                    "payment_mode": "Cash",
                    "customer_name": "Do not disclose",
                }
            ],
            "locations": [{"id": 1, "name": "North Pier"}],
            "items": [{"id": 5, "name": "Blue kite", "warranty_months": 12}],
            "variants": [{"id": 4, "item_id": 5, "price": 250}],
            "lines": [
                {"order_id": "AB-12", "variant_id": 4, "qty": 2, "unit_price": Decimal("210.25")},
                {"order_id": "AB-11", "variant_id": 4, "qty": 17, "unit_price": 9},
            ],
            "policies": [
                {"key": "returns", "text": "Returns accepted within 15 days after delivery."},
                {"key": "financing", "text": "EMI for orders above Rs 420.50 with approved cards."},
                {"key": "shipping", "text": "Free shipping on orders of Rs 420.50 or more."},
                {"key": "cancellation", "text": "Free cancellation before shipping."},
                {"key": "pet_access", "text": "Leashed dogs welcome."},
            ],
            "today": date(2024, 3, 19),
        }

    def test_order_summary(self):
        response = solve("Where is my order AB-12?", self.data, [])
        self.assertIn("North Pier", response)
        self.assertIn("29 Feb 2024", response)
        self.assertNotIn("Do not disclose", response)
        self.assertIn("Cash", solve("How did I pay?", self.data, []))

    def test_historical_receipt(self):
        response = solve("What did I order?", self.data, [])
        self.assertIn("Blue kite", response)
        self.assertIn("210.25", response)
        self.assertNotIn("250", response)
        self.assertNotIn("17", response)

    def test_windows(self):
        self.assertIn("closed on 15 Mar 2024", solve("Can I return it?", self.data, []))
        self.assertIn("28 Feb 2025", solve("Is this covered by warrenty?", self.data, []))

    def test_price_boundary(self):
        self.assertIn("Below the required price", solve("Do I get EMI?", self.data, []))
        self.assertIn("Delivery is free", solve("How much for shipping charges?", self.data, []))

    def test_cancellation(self):
        self.data["orders"][0]["status"] = "pending"
        self.assertIn("Yes", solve("Can I cancel?", self.data, []))
        self.data["orders"][0]["status"] = "shipped"
        self.assertNotIn("Yes", solve("Can I cancel?", self.data, []))

    def test_other_topics(self):
        self.data["orders"] = []
        self.assertEqual(
            "Leashed dogs welcome.", solve("What is your pet access policy?", self.data, [])
        )
        self.assertIsNone(solve("Delivery time to Goa?", self.data, []))
        self.assertIsNone(solve("Is the sky blue?", self.data, []))
        self.assertIsNone(solve("What is your refund policy?", self.data, []))

    def test_booking_without_receipt_table(self):
        self.data["lines"] = []
        self.data["orders"] = [
            {
                "id": "BC221",
                "item_id": 5,
                "status": "confirmed",
                "scheduled_for": datetime(2027, 7, 1, 16, 45),
            }
        ]
        reply = solve("When is my booking BC221?", self.data, [])
        self.assertIn("Blue kite", reply)
        self.assertIn("1 Jul 2027 at 16:45", reply)
        self.assertNotIn("250", reply)

    def test_promised_and_actual(self):
        self.data["orders"][0]["promised_delivery"] = date(2024, 2, 27)
        self.assertIn("2 days late", solve("Was my order late?", self.data, []))
        self.assertIsNone(solve("Give me the tracking link", self.data, []))

    def test_order_currency_does_not_silently_change(self):
        self.data["orders"][0]["currency"] = "USD"
        self.assertIn("USD 420.5", solve("What did I pay?", self.data, []))
        self.assertNotIn("Delivery is free", solve("What are my delivery charges?", self.data, []))

    def test_competing_policies(self):
        self.data["orders"] = []
        self.data["policies"].append(
            {"key": "shipping_time", "text": "Shipping takes 3 business days."}
        )
        self.assertIn("3 business days", solve("Delivery time?", self.data, []))
        self.assertIn("420.50", solve("Delivery cost?", self.data, []))


if __name__ == "__main__":
    unittest.main()
