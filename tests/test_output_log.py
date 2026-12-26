import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from output_log import TeeStream, tee_output


class OutputLogTests(unittest.TestCase):
    def test_mirrors_stdout_and_stderr_and_restores_streams(self):
        console_out = io.StringIO()
        console_err = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "新目录" / "log.txt"
            with patch("sys.stdout", console_out), patch("sys.stderr", console_err):
                with tee_output(path) as log_path:
                    self.assertEqual(log_path, path)
                    print("读取配置：测试")
                    print("错误信息", file=sys.stderr)
                self.assertIs(sys.stdout, console_out)
                self.assertIs(sys.stderr, console_err)
            expected = console_out.getvalue() + console_err.getvalue()
            self.assertEqual(path.read_text(encoding="utf-8"), expected)
            self.assertIn("读取配置：测试", expected)
            self.assertIn("错误信息", expected)

    def test_replaces_previous_log_and_restores_after_exception(self):
        original = sys.stdout
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            path.write_text("上一次运行\n", encoding="utf-8")
            with patch("sys.stdout", io.StringIO()):
                with self.assertRaises(RuntimeError):
                    with tee_output(path):
                        print("本次运行")
                        raise RuntimeError("boom")
            self.assertIs(sys.stdout, original)
            self.assertEqual(path.read_text(encoding="utf-8"), "本次运行\n")
            self.assertNotIn("上一次运行", path.read_text(encoding="utf-8"))

    def test_log_file_exists_even_when_nothing_is_printed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            with tee_output(path):
                pass
            self.assertEqual(path.read_text(encoding="utf-8"), "")

    def test_tee_survives_a_closed_console_stream_but_still_logs(self):
        log = io.StringIO()
        tee = TeeStream(None, log)
        self.assertEqual(tee.write("仍可写入日志"), 6)
        self.assertEqual(log.getvalue(), "仍可写入日志")


if __name__ == "__main__":
    unittest.main(verbosity=2)
