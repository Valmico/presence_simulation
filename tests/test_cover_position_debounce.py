"""Standalone tests of the actual HistoryManager filter (no HA required)."""
import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
import unittest

source = Path(__file__).resolve().parents[1] / "custom_components/presence_simulation/history.py"
tree = ast.parse(source.read_text(encoding="utf-8"))
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HistoryManager")
cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "filter_cover_positions"]
exec(compile(ast.Module(body=[cls], type_ignores=[]), str(source), "exec"))
filter_positions = HistoryManager.filter_cover_positions


def state(t, position=None, status="open", tilt=None):
    attrs = {} if position is None else {"current_position": position}
    if tilt is not None:
        attrs["current_tilt_position"] = tilt
    return SimpleNamespace(
        state=status, attributes=attrs,
        last_updated=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=t),
    )


class TestCoverDebounce(unittest.TestCase):
    def filter(self, rows, seconds=30):
        return filter_positions({"cover.test": rows}, seconds)["cover.test"]

    def test_closing_burst(self):
        rows = [state(0,100),state(100,72),state(105,44),state(110,16),state(115,0,"closed")]
        self.assertEqual(self.filter(rows), [rows[0],rows[-1]])

    def test_partial_position_and_separate_move(self):
        rows = [state(0,0,"closed"),state(10,25),state(20,50),state(100,100)]
        self.assertEqual(self.filter(rows), [rows[0],rows[2],rows[3]])

    def test_long_movement(self):
        rows = [state(0,100),state(100,80),state(125,60),state(150,40),state(175,20),state(200,0,"closed")]
        self.assertEqual(self.filter(rows), [rows[0],rows[-1]])

    def test_disabled(self):
        rows = [state(0,100),state(10,50),state(20,0,"closed")]
        self.assertEqual(self.filter(rows,0),rows)

    def test_other_domains(self):
        rows = [state(0,100),state(10,50),state(20,0,"closed")]
        history = {"light.test": rows}
        self.assertEqual(filter_positions(history,30),history)

    def test_unavailable_barrier(self):
        rows = [state(0,100),state(10,50),state(15,status="unavailable"),state(20,0,"closed")]
        self.assertEqual(self.filter(rows),rows)

    def test_tilt_changes(self):
        rows = [state(0,100,tilt=0),state(10,50,tilt=50),state(20,50,tilt=80)]
        self.assertEqual(self.filter(rows),rows)

    def test_no_position_support(self):
        rows = [state(0,status="closed"),state(10),state(20,status="closed")]
        self.assertEqual(self.filter(rows),rows)

    def test_motion_status(self):
        rows = [state(0,100),state(10,75),state(15,50,"closing"),state(20,0,"closed")]
        self.assertEqual(self.filter(rows),[rows[0],rows[2],rows[3]])

    def test_exact_boundary(self):
        rows = [state(0,100),state(100,50),state(130,0,"closed")]
        self.assertEqual(self.filter(rows),[rows[0],rows[-1]])

    def test_beyond_boundary(self):
        rows = [state(0,100),state(100,50),state(131,0,"closed")]
        self.assertEqual(self.filter(rows),rows)

    def test_independent_entities(self):
        a = [state(0,100),state(100,50),state(130,0,"closed")]
        b = [state(0,0,"closed"),state(115,20)]
        self.assertEqual(filter_positions({"cover.a":a,"cover.b":b},30),{"cover.a":[a[0],a[-1]],"cover.b":b})


if __name__ == "__main__":
    unittest.main()
