"""Run from the repository root with python -m unittest -v."""

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tokenwindow_diff import Counts, audit, count_texts, read_counts

DEMO = """\
{"id":"manual","before":88,"after":93}
{"id":"search","before":96,"after":79}
{"id":"faq","before":64,"after":51}
"""


class ReportTests(unittest.TestCase):
    def test_total_savings_can_hide_a_new_overflow(self):
        report = audit(read_counts(io.StringIO(DEMO)), 100, reserve=10)
        self.assertEqual((report.requests, report.delta), (3, -25))
        self.assertEqual((report.before_total, report.after_total), (248, 223))
        self.assertEqual((report.newly_over, report.recovered, report.still_over), (1, 1, 0))
        self.assertEqual(report.examples[0].id, "manual")
        self.assertEqual(report.examples[0].over_by, 3)

    def test_all_count_pairs_at_window_boundaries(self):
        for old in range(1, 5):
            for new in range(1, 5):
                for a in range(6):
                    for b in range(6):
                        with self.subTest(old=old, new=new, before=a, after=b):
                            report = audit([Counts("x", a, b)], old, new_window=new)
                            self.assertEqual(report.newly_over, int(a <= old and b > new))
                            self.assertEqual(report.recovered, int(a > old and b <= new))
                            self.assertEqual(report.still_over, int(a > old and b > new))

    def test_smaller_window_can_break_unchanged_text(self):
        report = audit([Counts("x", 9, 9)], 11, new_window=10, reserve=2)
        self.assertEqual((report.before_budget, report.after_budget), (9, 8))
        self.assertEqual(report.newly_over, 1)
        self.assertEqual(report.delta, 0)

    def test_zero_count_and_exact_fit(self):
        report = audit([Counts("empty", 0, 0), Counts("full", 8, 8)], 10, reserve=2)
        self.assertEqual((report.newly_over, report.still_over), (0, 0))

    def test_example_limit_does_not_limit_counts(self):
        rows = (Counts(str(i), 2, 3) for i in range(40))
        report = audit(rows, 2, examples=2)
        self.assertEqual(report.newly_over, 40)
        self.assertEqual([row.id for row in report.examples], ["0", "1"])

    def test_custom_counters_do_not_put_text_in_report(self):
        samples = [("a", "private, text!"), ("b", "नमस्ते")]
        rows = count_texts(
            samples, lambda x: len(x.split()), lambda x: len(re.findall(r"\w+|[^\w\s]", x))
        )
        report = audit(rows, 2)
        self.assertEqual(report.examples[0].id, "a")
        self.assertEqual(report.examples[0].after, 4)
        self.assertNotIn("private", str(report.to_dict()))

    def test_reject_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError, "record 2: duplicate id"):
            audit([Counts("a", 1, 2), Counts("a", 8, 0)], 6)

    def test_reject_bad_parameters(self):
        for options in ({"reserve": 5}, {"new_window": 2, "reserve": 3},
                        {"new_window": 0}, {"reserve": -1}, {"examples": -1},
                        {"examples": False}, {"reserve": 0.5}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                audit([Counts("a", 1, 2)], 5, **options)

    def test_reject_invalid_counts_in_python_api(self):
        for item in [True, None, -2, 1.5, "90"]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                audit([Counts("a", item, 2)], 5)


class InputTests(unittest.TestCase):
    def test_error_refers_to_physical_line(self):
        for bad in ["[]", "{}", "{", '{"id":"a","before":1,"after":false}',
                    '{"id":"x","before":4,"after":2,"after":3}',
                    '{"id":"a","before":2,"after":3,"text":"private"}',
                    '{"id":"  ","before":0,"after":0}']:
            with self.subTest(line=bad), self.assertRaisesRegex(ValueError, "line 5"):
                list(read_counts(io.StringIO(DEMO + "\n" + bad)))

    def test_blank_input_is_not_a_pass(self):
        with self.assertRaisesRegex(ValueError, "no requests"):
            audit(read_counts([" ", "\n"]), 2)

    def test_labels_are_escaped_in_terminal_output(self):
        report = audit([Counts("x\n\x1b[31m", 1, 4)], 3)
        self.assertNotIn("\x1b", report.summary())
        self.assertIn(r"x\n\u001b", report.summary())


class CommandTests(unittest.TestCase):
    def run_tool(self, *flags, data=DEMO):
        return subprocess.run(
            [sys.executable, "-m", "tokenwindow_diff", "--window", "100",
             "--reserve", "10", *flags],
            input=data, capture_output=True, text=True, check=False,
        )

    def test_stdin_default_report(self):
        process = self.run_tool()
        self.assertEqual(process.returncode, 0)
        self.assertIn("248 -> 223 (-25)", process.stdout)

    def test_json_and_gate_with_labels_suppressed(self):
        process = self.run_tool("--json", "--fail-on-new", "--examples", "0")
        self.assertEqual(process.returncode, 1)
        result = json.loads(process.stdout)
        self.assertEqual(result["examples"], [])
        self.assertEqual(result["newly_over"], 1)
        self.assertEqual(result["delta"], -25)
        self.assertNotIn("manual", process.stdout)

    def test_existing_overflow_does_not_fail_gate(self):
        process = self.run_tool("--fail-on-new", data='{"id":"a","before":96,"after":100}')
        self.assertEqual(process.returncode, 0)

    def test_file_input_and_unicode(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "counts.jsonl"
            path.write_text(DEMO.replace("manual", "日本語"), encoding="utf-8")
            process = self.run_tool(str(path), "--json", data="")
        self.assertEqual(process.returncode, 0)
        self.assertEqual(json.loads(process.stdout)["examples"][0]["id"], "日本語")

    def test_invalid_input_returns_two_with_no_partial_report(self):
        process = self.run_tool("--fail-on-new", data=DEMO + "private bad line")
        self.assertEqual(process.returncode, 2)
        self.assertIn("line 4", process.stderr)
        self.assertNotIn("private", process.stderr)
        self.assertEqual(process.stdout, "")


if __name__ == "__main__":
    unittest.main()
