import unittest
from datetime import datetime, timezone

from incident_intelligence import (
    classify_question,
    period_bounds,
    render_detection_summary,
    render_knowledge,
)


class IntentClassificationTests(unittest.TestCase):
    def test_requested_categories_route_deterministically(self):
        cases = {
            "When was the last fire?": "latest",
            "How many fires have been detected?": "statistics",
            "Which incident type repeats most?": "repeated",
            "Are incidents increasing?": "trend",
            "What is the average gap between incidents?": "frequency",
            "Show monthly history": "history",
            "What caused the latest fire?": "cause",
            "Which area has the most incidents?": "location",
            "Common Verified Causes": "cause",
            "Safety Recommendations": "knowledge",
            "Latest Fire Incident": "latest",
            "Today’s Detection Summary": "statistics",
            "Monthly Incident Report": "statistics",
            "Repeated Hazards": "repeated",
            "There is a fire right now": "emergency",
            "Compare 2026-01-01 to 2026-01-31 vs 2026-02-01 to 2026-02-28": "compare",
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(classify_question(question).kind, expected)

    def test_data_and_safety_question_is_combined(self):
        intent = classify_question("What was the latest smoke detection and how can we reduce the risk?")
        self.assertEqual(intent.kind, "combined")
        self.assertEqual(intent.hazard, "smoke")

    def test_unknown_question_can_use_optional_fallback(self):
        self.assertIsNone(classify_question("Explain the physics of flame propagation in a novel material"))


class FormattingAndTimeTests(unittest.TestCase):
    def test_today_uses_the_user_timezone_boundaries(self):
        now = datetime(2026, 5, 3, 1, 0, tzinfo=timezone.utc)
        start, end = period_bounds("today", "Asia/Kolkata", now)
        self.assertEqual(start.isoformat(), "2026-05-03T00:00:00+05:30")
        self.assertEqual(end.isoformat(), "2026-05-04T00:00:00+05:30")

    def test_empty_detection_summary_does_not_claim_no_hazard(self):
        result = render_detection_summary({"fire": 0, "smoke": 0, "smoking": 0}, "today")
        self.assertIn("no matching detection records", result)
        self.assertIn("does not prove", result)

    def test_knowledge_answers_are_explicitly_general(self):
        result = render_knowledge("electrical")
        self.assertIn("General safety guidance", result)
        self.assertIn("U.S. Fire Administration", result)


if __name__ == "__main__":
    unittest.main()
