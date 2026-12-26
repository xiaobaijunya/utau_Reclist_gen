import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import check_presamp


ROOT = Path(__file__).resolve().parents[1]
SIMPLIFIED = ROOT / "risku简化版presamp.ini"
OPTIMIZED = ROOT / "risku优化版presamp.ini"


class PresampCheckerTests(unittest.TestCase):
    def test_simplified_real_file(self):
        text, _encoding = check_presamp.read_presamp_file(SIMPLIFIED)
        result = check_presamp.analyze_presamp(text)
        self.assertTrue(result.readable)
        self.assertEqual(len(result.vowel.occurrences), 405)
        self.assertEqual(len(result.consonant.occurrences), 393)
        self.assertEqual(
            result.only_vowel,
            ["a", "ai", "an", "ang", "ao", "e", "ei", "en", "er", "o", "ong", "ou"],
        )
        self.assertEqual(result.only_consonant, [])
        self.assertEqual(result.vowel.duplicates, {})
        self.assertEqual(result.consonant.duplicates, {})
        report = check_presamp.format_report(result, SIMPLIFIED, "utf-8-sig")
        self.assertIn(
            "\n  a,ai,an,ang,ao,e,ei,en,er,o,ong,ou\n",
            report,
        )

    def test_optimized_real_file_is_consistent(self):
        text, _encoding = check_presamp.read_presamp_file(OPTIMIZED)
        result = check_presamp.analyze_presamp(text)
        self.assertTrue(result.readable)
        self.assertEqual(len(result.vowel.occurrences), 406)
        self.assertEqual(len(result.consonant.occurrences), 393)
        self.assertEqual(
            result.only_vowel,
            ["a", "ai", "an", "ang", "ao", "e", "ei", "en", "eng", "er", "o", "ong", "ou"],
        )
        self.assertEqual(result.only_consonant, [])
        self.assertEqual(result.consonant.duplicates, {})
        self.assertEqual(result.vowel.duplicates, {})

    def test_synthetic_single_sided_and_duplicates(self):
        text = "\n".join(
            [
                "[VOWEL]",
                "a=a=a,ba,ba=100",
                "i=i=i,bi=100",
                "[CONSONANT]",
                "b=ba,bi,bi=0",
                "c=ca,ba=0",
            ]
        )
        result = check_presamp.analyze_presamp(text)
        self.assertTrue(result.readable)
        self.assertEqual(result.only_vowel, ["a", "i"])
        self.assertEqual(result.only_consonant, ["ca"])
        self.assertEqual(set(result.vowel.duplicates), {"ba"})
        self.assertEqual(set(result.consonant.duplicates), {"bi", "ba"})
        self.assertEqual(len(result.vowel.duplicates["ba"]), 2)
        self.assertEqual(len(result.consonant.duplicates["ba"]), 2)

    def test_missing_section_and_malformed_line(self):
        missing = check_presamp.analyze_presamp("[VOWEL]\na=a=ba=100\n")
        self.assertFalse(missing.consonant.found)
        self.assertFalse(missing.readable)
        self.assertEqual(missing.only_vowel, ["ba"])
        self.assertTrue(any("未找到 [CONSONANT]" in issue for issue in missing.consonant.issues))

        malformed = check_presamp.analyze_presamp(
            "[VOWEL]\na=a=ba=100\n这一行格式错误\n[CONSONANT]\nb=ba=0\n"
        )
        self.assertFalse(malformed.readable)
        self.assertEqual(len(malformed.vowel.issues), 1)
        self.assertIn("第 3 行格式错误", malformed.vowel.issues[0])
        self.assertEqual(malformed.only_vowel, [])

    def test_cli_accepts_quoted_path_with_spaces(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            path = Path(tmp) / "folder with spaces" / "sample.ini"
            path.parent.mkdir()
            path.write_text("[VOWEL]\na=a=ba=100\n[CONSONANT]\nb=ba=0\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = check_presamp.main([f'"{path}"'])
            self.assertEqual(code, 0)
            report = output.getvalue()
            self.assertIn("[VOWEL] 成功", report)
            self.assertIn("[CONSONANT] 成功", report)
            self.assertIn("读取检查通过", report)

    def test_main_rejects_missing_path(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = check_presamp.main(["Z:\\不存在的文件.ini"])
        self.assertEqual(code, 2)
        self.assertIn("找不到文件", output.getvalue())
        self.assertEqual(check_presamp.clean_input_path('  "a b.ini"  '), "a b.ini")


if __name__ == "__main__":
    unittest.main(verbosity=2)
