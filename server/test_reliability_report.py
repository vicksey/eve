import io
import unittest
from contextlib import redirect_stdout

from reliability_report import summarize


class ReliabilityReportTests(unittest.TestCase):
    def test_gaps_duplicates_restarts_and_invalid_sensors_are_visible(self):
        def sample(boot, sequence, uptime):
            return {"boot_id": boot, "sequence": str(sequence), "uptime_ms": str(uptime),
                    "soil_pct": "-1", "temp_c": "23", "humidity": "nan"}
        rows = [sample("first", 1, 0), sample("first", 3, 60000),
                sample("first", 3, 60000), sample("restart", 1, 0)]
        output = io.StringIO()
        with redirect_stdout(output):
            summarize(rows)
        report = output.getvalue()
        self.assertIn("boot sessions: 2", report)
        self.assertIn("2 unique samples; 1 duplicate deliveries", report)
        self.assertIn("Missing sequence numbers through 3: 1", report)
        self.assertIn("Valid soil_pct: 0/2", report)
        self.assertIn("Valid temp_c: 2/2", report)
        self.assertIn("Valid humidity: 0/2", report)


if __name__ == "__main__":
    unittest.main()
