#!/usr/bin/env python3
"""Checks for the README progress block, badge and history.

The figures here are synthetic; nothing reads decomp/progress.json or a ROM.
Every file the tests write goes in a temporary directory.
"""

from __future__ import annotations

import datetime as dt
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import progress_visual as pv  # noqa: E402

TOTAL = 2_097_152


def figures(done: int, code: int, data: int, total: int = TOTAL,
            measured: str | None = None) -> dict:
    now = {"done": done, "code": code, "data": data, "total": total}
    if measured is not None:
        now["measured"] = measured
    return now


class PercentTests(unittest.TestCase):
    def test_share_of_the_whole(self) -> None:
        for done in (0, 25, 50, 75, 100):
            self.assertEqual(pv.pct(done, 100), float(done))

    def test_no_total_is_zero(self) -> None:
        self.assertEqual(pv.pct(7, 0), 0.0)


class BadgeTests(unittest.TestCase):
    def test_colour_thresholds(self) -> None:
        cases = [
            (0, "red"),
            (24, "red"),
            (25, "orange"),
            (49, "orange"),
            (50, "yellow"),
            (74, "yellow"),
            (75, "yellowgreen"),
            (99, "yellowgreen"),
            (100, "brightgreen"),
        ]
        for done, colour in cases:
            with self.subTest(done=done):
                badge = pv.badge(figures(done, 0, done, 100))
                self.assertEqual(badge["color"], colour)

    def test_message_is_the_formatted_percentage(self) -> None:
        badge = pv.badge(figures(1, 0, 1, 8))
        self.assertEqual(badge["schemaVersion"], 1)
        self.assertEqual(badge["label"], "decomp DONE")
        self.assertEqual(badge["message"], "12.50%")


class ReadmeBlockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.done, self.code = 1_048_576, 600_000
        self.data = self.done - self.code
        self.block = pv.readme_block(
            figures(self.done, self.code, self.data, measured="2020-01-02"), "abc12345"
        )
        self.lines = self.block.splitlines()

    def test_markers_are_the_first_and_last_lines(self) -> None:
        self.assertTrue(self.block.startswith(pv.START))
        self.assertTrue(self.block.endswith(pv.END))
        self.assertEqual(self.lines[0], pv.START)
        self.assertEqual(self.lines[-1], pv.END)

    def test_thousands_separators_and_commit(self) -> None:
        self.assertIn(f"{self.done:,} / {TOTAL:,} bytes", self.block)
        self.assertIn("1,048,576", self.block)
        self.assertIn("2,097,152", self.block)
        self.assertIn("(measured 2020-01-02 at `abc12345`)", self.block)

    def test_bar_is_twenty_cells(self) -> None:
        match = re.search(r"`([█░]+)`", self.block)
        self.assertIsNotNone(match)
        bar = match.group(1)
        self.assertEqual(len(bar), 20)
        self.assertEqual(bar.count("█"), round(pv.pct(self.done, TOTAL) / 5))

    def test_table_rows_add_up(self) -> None:
        values = {}
        for line in self.lines:
            if not line.startswith("|"):
                continue
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) != 3:
                continue
            label = cells[0].replace("**", "")
            if label in ("DONE", "DONE code", "DONE data", "still INCBIN"):
                values[label] = int(cells[1].replace("**", "").replace(",", ""))
        self.assertEqual(
            values,
            {
                "DONE": self.done,
                "DONE code": self.code,
                "DONE data": self.data,
                "still INCBIN": TOTAL - self.done,
            },
        )
        self.assertEqual(values["DONE code"] + values["DONE data"], values["DONE"])
        self.assertEqual(values["DONE"] + values["still INCBIN"], TOTAL)

    def test_missing_measured_date_falls_back_to_today(self) -> None:
        block = pv.readme_block(figures(0, 0, 0), "abc12345")
        self.assertIn(f"(measured {dt.date.today().isoformat()} at `abc12345`)", block)


class UpdateReadmeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "README.md"
        self.prefix = "before the block\n\n"
        self.suffix = "\n\nafter the block\n"
        self.block = pv.START + "\nnew text\n" + pv.END
        self.path.write_text(self.prefix + pv.START + "\nold text\n" + pv.END + self.suffix)

    def test_replaces_only_the_marked_block(self) -> None:
        self.assertTrue(pv.update_readme(self.path, self.block))
        self.assertEqual(self.path.read_text(), self.prefix + self.block + self.suffix)

    def test_second_identical_run_reports_no_change(self) -> None:
        self.assertTrue(pv.update_readme(self.path, self.block))
        self.assertFalse(pv.update_readme(self.path, self.block))
        self.assertEqual(self.path.read_text(), self.prefix + self.block + self.suffix)

    def test_readme_block_output_is_stable(self) -> None:
        block = pv.readme_block(figures(1_048_576, 600_000, 448_576), "abc12345")
        self.assertTrue(pv.update_readme(self.path, block))
        self.assertFalse(pv.update_readme(self.path, block))

    def test_missing_markers_exits_with_an_error(self) -> None:
        self.path.write_text("no markers here\n")
        with self.assertRaises(SystemExit) as caught:
            pv.update_readme(self.path, "new block")
        self.assertIn(pv.START, str(caught.exception))
        self.assertEqual(self.path.read_text(), "no markers here\n")


class HistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "nested" / "history.tsv"

    def test_missing_history_reads_as_empty(self) -> None:
        self.assertEqual(pv.read_history(self.path), [])

    def test_round_trip_keeps_numbers_and_blanks(self) -> None:
        rows = [
            {"date": "2020-01-01T00:00:00+00:00", "commit": "abc12345", "done": 10,
             "code": 4, "data": 6, "total": 100},
            {"date": "2020-01-02T00:00:00+00:00", "commit": "def67890", "done": 20,
             "code": None, "data": None, "total": None},
        ]
        pv.write_history(self.path, rows)
        self.assertEqual(self.path.read_text().splitlines()[0], "\t".join(pv.FIELDS))
        self.assertEqual(pv.read_history(self.path), rows)

    def test_header_only_is_empty(self) -> None:
        pv.write_history(self.path, [])
        self.assertEqual(pv.read_history(self.path), [])


class RecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = figures(30, 10, 20, 100)
        self.rows = [
            {"date": "2020-01-01T00:00:00+00:00", "commit": "abc12345", "done": 30,
             "code": 10, "data": 20, "total": 100},
        ]

    def test_empty_history_gets_one_row(self) -> None:
        rows = pv.record([], self.now, "abc12345")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["commit"], "abc12345")
        self.assertEqual((rows[0]["done"], rows[0]["code"], rows[0]["data"]), (30, 10, 20))
        self.assertRegex(rows[0]["date"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")

    def test_same_figures_are_not_recorded_twice(self) -> None:
        self.assertIs(pv.record(self.rows, self.now, "def67890"), self.rows)
        self.assertEqual(len(self.rows), 1)

    def test_only_done_code_and_data_are_compared(self) -> None:
        # record() ignores total and commit, so a rebuild at a new address does
        # not add a point to the chart.
        other = dict(self.rows[0], commit="def67890", total=200)
        rows = [other]
        self.assertIs(pv.record(rows, self.now, "def67890"), rows)

    def test_changed_data_appends_a_row(self) -> None:
        changed = figures(31, 10, 21, 100)
        rows = pv.record(self.rows, changed, "def67890")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], self.rows[0])
        self.assertEqual((rows[1]["done"], rows[1]["code"], rows[1]["data"]), (31, 10, 21))


if __name__ == "__main__":
    unittest.main()
