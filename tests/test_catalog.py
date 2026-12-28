"""Fictional fixtures from unrelated sectors. No competition data is required."""

import unittest
from datetime import time
from decimal import Decimal

from groundline.catalog import resolve, solve


def demo():
    return {
        "locations": [
            {
                "id": 1,
                "name": "River Walk",
                "city": "Lakeside",
                "has_parking": True,
                "opens_at": time(7, 30),
                "closes_at": time(19),
                "weekly_off": "Sunday",
            },
            {"id": 2, "name": "Harbour", "city": "Lakeside", "has_parking": False},
            {"id": 3, "name": "Willows", "city": "Hilltop", "has_parking": False},
        ],
        "items": [
            {
                "id": 6,
                "name": "Sunrise Brew",
                "category": "Coffee",
                "status": "active",
                "is_vegan": True,
            },
            {"id": 7, "name": "Rocket Brew", "category": "Coffee", "status": "retired"},
            {
                "id": 8,
                "name": "Terrace",
                "category": "Coffee",
                "status": "active",
                "is_vegan": False,
            },
            {"id": 9, "name": "Fennel", "category": "Tea", "status": "active", "is_vegan": False},
        ],
        "variants": [
            {"id": 52, "item_id": 6, "size": "Large", "mrp": 200, "price": Decimal("125.50")},
            {"id": 53, "item_id": 6, "size": "Regular", "price": 95},
            {"id": 54, "item_id": 6, "size": "Mini", "price": 30, "sellable": False},
            {"id": 55, "item_id": 7, "size": "Large", "price": 40},
            {"id": 56, "item_id": 8, "size": "Large", "price": 150},
            {"id": 57, "item_id": 9, "size": "Small", "price": 75},
        ],
        "stock": [
            {"location_id": 1, "variant_id": 52, "qty": 0},
            {"location_id": 2, "variant_id": 52, "qty": 11},
            {"location_id": 3, "variant_id": 52, "qty": 12},
            {"location_id": 1, "variant_id": 53, "qty": 4},
        ],
    }


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.data = demo()

    def test_new_city_and_size_reset_independently(self):
        first = "Is the large Sunrise Brew in stock at River Walk?"
        msg = solve(first, self.data, [])
        self.assertIn("out of stock", msg)
        self.assertIn("Harbour has 11", msg)
        self.assertNotIn("Willows", msg)
        self.assertIn("River Walk has 4", solve("and regular?", self.data, [first]))
        self.assertIn("Willows has 12", solve("Which other locations have it?", self.data, [first]))

    def test_no_candidates_is_not_evidence_of_zero(self):
        self.assertIsNone(solve("Is Terrace in stock at River Walk?", self.data, []))
        self.assertIsNone(solve("What time does the store in Atlantis open?", self.data, []))

    def test_price_visibility(self):
        self.assertIn("95", solve("Show me the cheapest coffee", self.data, []))
        self.assertEqual([52], [r["id"] for r in resolve("large coffees under 150", self.data, [])])
        self.assertIn("retired", solve("Do you have Rocket Brew?", self.data, []))

    def test_spelling_and_arithmetic(self):
        self.assertIn("376.5", solve("How much for 3 large Sunrize coffees?", self.data, []))
        self.assertIn("37.25%", solve("Discount on large Sunrise", self.data, []))
        self.assertIn("190", solve("How much would two regular coffees cost?", self.data, []))
        self.assertIn("95", solve("Price of Sun Rise regular?", self.data, []))

    def test_cross_product_comparison(self):
        answer = solve("Which is cheaper, large Sunrise or Terrace?", self.data, [])
        self.assertIn("24.50", answer)
        self.assertNotIn("Regular", answer)
        self.assertNotIn("Rocket", answer)
        self.assertIn("37.25%", solve("Biggest discount on coffee?", self.data, []))

    def test_totals_only_in_requested_region(self):
        answer = solve("Total stock of large Sunrise in Lakeside?", self.data, [])
        self.assertIn("11 in total", answer)
        self.assertNotIn("Willows", answer)

    def test_inline_balances(self):
        supplies = {
            "items": [dict(id=1, name="Binder", price=25, qty=3), dict(id=2, name="Folio", qty=0)]
        }
        self.assertIn("3 available", solve("Binder stock?", supplies, []))
        self.assertIn("out of stock", solve("Is Folio in stock?", supplies, []))

    def test_unsupported_dimension_does_not_broaden_the_answer(self):
        menu = {"items": [dict(id=1, name="Juice", size="250 ml", price=55)]}
        self.assertIn("No matching", solve("Juice 500 ml", menu, []))
        self.assertEqual([], resolve("Juice 500 ml", menu, []))

    def test_hours_and_amenities(self):
        answer = solve("When does River Walk open?", self.data, [])
        self.assertIn("7:30 AM", answer)
        self.assertIn("7 PM", answer)
        self.assertIn("Sunday", answer)
        with_parking = solve("Which branches have parking?", self.data, [])
        self.assertIn("River Walk", with_parking)
        self.assertNotIn("Willows", with_parking)
        self.assertIn("no parking", solve("Does Harbour have parking?", self.data, []))
        self.assertIsNone(solve("Does Harbour have a helipad?", self.data, []))

    def test_dietary_flag(self):
        result = solve("Which coffees are vegan?", self.data, [])
        self.assertIn("Sunrise", result)
        self.assertNotIn("Terrace", result)

    def test_unsupported_properties(self):
        self.assertIsNone(solve("Does Sunrise Brew contain peanuts?", self.data, []))
        self.assertIsNone(solve("Does Sunset coffee come in large?", self.data, []))
        self.assertIsNone(solve("When will Sunrise come back in stock?", self.data, []))

    def test_clinic(self):
        clinical = {
            "items": [
                dict(
                    id=1,
                    name="Rehab session",
                    specialty="Physiotherapy",
                    price=650,
                    duration_minutes=45,
                    location_id=2,
                    staff_notes="never reveal",
                ),
                dict(
                    id=2,
                    name="Recovery session",
                    specialty="Physiotherapy",
                    price=850,
                    duration_minutes=60,
                    location_id=1,
                ),
            ],
            "locations": self.data["locations"],
        }
        answer = solve("How long is the physiotherapy session at Harbour?", clinical, [])
        self.assertIn("45", answer)
        self.assertNotIn("Recovery", answer)
        self.assertNotIn("never reveal", answer)

    def test_subscription(self):
        plans = {
            "items": [
                dict(
                    id=1, name="Solo", category="Plan", price=50, currency="USD", validity_days=10
                ),
                dict(
                    id=2, name="Flex", category="Plan", price=75, currency="USD", validity_days=30
                ),
            ]
        }
        answer = solve("Validity of Flex?", plans, [])
        self.assertIn("30", answer)
        self.assertIn("USD 75", answer)
        self.assertNotIn("Solo", answer)

    def test_inferred_service_units_and_language(self):
        school = {
            "locations": self.data["locations"],
            "items": [
                dict(
                    id=90,
                    name="Counterpoint",
                    category="Music",
                    language="French",
                    price=60,
                    duration_minutes=80,
                ),
                dict(id=91, name="Sight Reading", category="Music", language="English", price=30),
                dict(
                    id=92,
                    name="Ensemble",
                    category="Music",
                    language="French",
                    price=20,
                    status="inactive",
                ),
            ],
            "stock": [
                dict(location_id=1, variant_id=90, qty=0, stock_unit="seats"),
                dict(location_id=2, variant_id=90, qty=1, stock_unit="seats"),
            ],
        }
        self.assertIn("Sight Reading", solve("Which is the cheapest music course?", school, []))
        listing = solve("Which courses are available in French?", school, [])
        self.assertIn("Counterpoint in French", listing)
        self.assertNotIn("Ensemble", listing)
        self.assertIn("1 seat available", listing)
        self.assertIn(
            "0 seats available", solve("How many seats at River Walk for Counterpoint?", school, [])
        )
        self.assertIn("80 minutes", solve("How long is Counterpoint?", school, []))
        self.assertIn("River Walk", solve("Which campuses have parking?", school, []))


if __name__ == "__main__":
    unittest.main()
