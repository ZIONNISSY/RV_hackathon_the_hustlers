import tempfile, unittest
from pathlib import Path
import app


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app.DB = Path(self.tmp.name) / "t.db"
        app.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_lifecycle(self):
        sid = app.create("Acme", "Scranton", 5)
        app.update(sid, "delay")
        for _ in app.FLOW[1:]:
            app.update(sid, "advance")
        s = app.snapshot()["shipments"][0]
        self.assertEqual((s["status"], s["delayed"]), ("Delivered", 0))
        with self.assertRaises(ValueError):
            app.update(sid, "advance")

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            app.create("", "Scranton", 5)


if __name__ == "__main__":
    unittest.main()
