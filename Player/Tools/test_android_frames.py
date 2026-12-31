"""Exercise the Perfetto query on synthetic FrameTimeline rows."""
import sqlite3
import unittest
from pathlib import Path

QUERY = Path(__file__).with_name("android_frames.sql").read_text()


class Frames(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE trace_bounds(start_ts);
            INSERT INTO trace_bounds VALUES (1000000000);
            CREATE TABLE process(upid, name);
            INSERT INTO process VALUES (1,'com.refluxplayer.app'), (2,'other');
            CREATE TABLE actual_frame_timeline_slice(
                upid, layer_name, ts, dur, surface_frame_token, display_frame_token, present_type);
        """)

    def frame(self, ms, layer="game", pid=1, status="On-time Present"):
        t = ms * 1000000
        self.db.executemany("INSERT INTO actual_frame_timeline_slice VALUES (?,?,?,?,?,?,?)", [
            (pid, layer, t - 500, 100, t, t, status),
            (3, None, t - 200, 200, None, t, "On-time Present"),
        ])

    def test_window(self):
        for ms in range(2960, 33001, 40):
            self.frame(ms)
        self.frame(3000)  # same presentation
        self.frame(3010, status="Dropped Frame")
        self.frame(3020, pid=2)
        self.frame(3030, layer="overlay")
        rows = {r["layer_name"]: r for r in self.db.execute(QUERY)}
        self.assertEqual(rows["overlay"]["bracketed"], 0)
        row = rows["game"]
        self.assertEqual((row["frames"], row["fps"], row["bracketed"]), (750, 25, 1))
        self.assertEqual((row["first_offset_ms"], row["tail_ms"]), (0, 40))
        self.assertEqual(row["max_ms"], 40)

    def test_nearest_rank(self):
        t = 2999
        self.frame(t)
        for dt in range(1, 101):
            t += dt
            self.frame(t)
        row, = self.db.execute(QUERY)
        self.assertEqual(row["bracketed"], 0)
        self.assertEqual(tuple(row)[-4:], (50, 95, 99, 100))


if __name__ == "__main__":
    unittest.main()
