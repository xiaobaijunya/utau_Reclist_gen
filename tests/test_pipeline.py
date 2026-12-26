import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import generate_suite
from reclist_optimizer import (
    GenerationConfig,
    build_oto_entries,
    compute_utilization,
    generate_reclist,
    load_presamp,
)


ROOT = Path(__file__).resolve().parents[1]
SIMPLIFIED = ROOT / "risku简化版presamp.ini"


class UtilizationTests(unittest.TestCase):
    def test_capacity_and_actual_useful_aliases(self):
        model = load_presamp(SIMPLIFIED)
        result = generate_reclist(
            model, GenerationConfig(length=8, restarts=3)
        )
        entries = build_oto_entries(result.rows, model)
        util = compute_utilization(model, result, entries)
        self.assertIsNotNone(util)
        self.assertEqual(util["capacity_per_row"], 15)
        self.assertEqual(util["theoretical_capacity"], len(result.rows) * 15)
        self.assertEqual(util["oto_total"], len(entries))
        self.assertEqual(util["start_c_aliases"], 19)
        self.assertEqual(util["vr_aliases"], 23)
        self.assertEqual(
            util["useful_aliases"],
            len(entries) - util["start_c_aliases"] - util["vr_aliases"],
        )
        self.assertAlmostEqual(
            util["utilization"],
            util["useful_aliases"] / util["theoretical_capacity"],
        )

    def test_explicit_r_rows_do_not_use_simple_capacity(self):
        model = load_presamp(SIMPLIFIED)
        result = generate_reclist(
            model, GenerationConfig(length=8, restarts=3, cover_start_cv=True)
        )
        entries = build_oto_entries(result.rows, model)
        self.assertIsNone(compute_utilization(model, result, entries))


class SuiteTests(unittest.TestCase):
    def test_chain_writes_named_folders_and_stats(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            out = Path(tmp) / "suite"
            with contextlib.redirect_stdout(io.StringIO()):
                code = generate_suite.main(
                    [
                        "--presets",
                        "simplified",
                        "--lengths",
                        "8",
                        "--modes",
                        "vv",
                        "novv",
                        "--orders",
                        "random",
                        "vowel",
                        "--restarts",
                        "3",
                        "--output-dir",
                        str(out),
                        "--quiet",
                    ]
                )
            self.assertEqual(code, 0)
            for name in ("8字vv", "8字novv", "8字vv_vowel", "8字novv_vowel"):
                folder = out / "简化版" / name
                for filename in (
                    "Reclist.txt",
                    "oto.ini",
                    "presamp_effective.ini",
                    "report.json",
                ):
                    self.assertTrue((folder / filename).is_file(), folder / filename)
            self.assertIn(
                "VV=a,ai,an,ang,ao,e,ei,en,er,o,ong,ou=0",
                (out / "简化版" / "8字novv" / "presamp_effective.ini").read_text(encoding="utf-8"),
            )
            self.assertNotIn(
                "VV=",
                (out / "简化版" / "8字vv" / "presamp_effective.ini").read_text(encoding="utf-8"),
            )
            md = (out / "录音表统计.md").read_text(encoding="utf-8")
            self.assertIn("8字vv", md)
            self.assertIn("8字novv", md)
            self.assertIn("8字vv_vowel", md)
            self.assertIn("顺序", md)
            self.assertIn("录音利用率", md)
            self.assertIn("presamp 预检查", md)
            payload = json.loads((out / "录音表统计.json").read_text(encoding="utf-8"))
            self.assertEqual(len(payload["records"]), 4)
            self.assertEqual(
                {r["order"] for r in payload["records"]}, {"random", "vowel"}
            )
            self.assertTrue(all(r["useful_aliases"] < r["theoretical_capacity"] for r in payload["records"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
