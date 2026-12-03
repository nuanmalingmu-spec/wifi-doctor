import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class WiFiDoctorTests(unittest.TestCase):
    def test_timestamp_contains_timezone(self):
        value = app.now_iso()
        self.assertIn("T", value)
        self.assertTrue("+" in value or value.endswith("Z"))

    def test_database_schema_and_history_insert(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / "test.sqlite3"
            sample = {
                "timestamp": app.now_iso(),
                "summary": "good",
                "checks": {
                    "gateway_ping": {"avg_ms": 2.5},
                    "internet_ping": {"avg_ms": 18.0, "loss_pct": 0.0},
                    "backup_ping": {"avg_ms": 20.0, "loss_pct": 0.0},
                    "dns": {"ok": True},
                },
            }
            with patch.object(app, "DB_PATH", db_path):
                app.init_db()
                app.save_history(sample)
                db = sqlite3.connect(db_path)
                try:
                    row = db.execute(
                        "SELECT summary,gateway_ms,internet_ms,packet_loss,dns_ok FROM history"
                    ).fetchone()
                finally:
                    db.close()
            self.assertEqual(row, ("good", 2.5, 18.0, 0.0, 1))

    def test_diagnosis_returns_expected_structure(self):
        snapshot = {
            "adapters": [{"Name": "Wi-Fi", "Status": "Up", "LinkSpeed": "866 Mbps"}],
            "active_adapters": [{"Name": "Wi-Fi", "Status": "Up"}],
            "gateway": "192.168.1.1",
            "dns_servers": [],
        }
        checks = {
            "gateway_ping": {"ok": True, "avg_ms": 2.0, "loss_pct": 0.0},
            "internet_ping": {"ok": True, "avg_ms": 20.0, "loss_pct": 0.0},
            "backup_ping": {"ok": True, "avg_ms": 22.0, "loss_pct": 0.0},
            "dns": {"ok": True, "duration_ms": 4.0},
            "https": {"ok": True, "duration_ms": 30.0},
        }
        with patch.object(app, "get_network_snapshot", return_value=snapshot), \
             patch.object(app, "ping_host", side_effect=[checks["gateway_ping"], checks["internet_ping"], checks["backup_ping"]]), \
             patch.object(app, "dns_check", return_value=checks["dns"]), \
             patch.object(app, "tcp_check", return_value=checks["https"]):
            result = app.diagnose()
        self.assertIn(result["summary"], {"good", "warning", "critical"})
        self.assertTrue(result["diagnosis"])
        self.assertIn("checks", result)


if __name__ == "__main__":
    unittest.main()
