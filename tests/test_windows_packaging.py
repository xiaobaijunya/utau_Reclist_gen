import io
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from windows_packaging import (
    console_support,
    entry_check_presamp,
    entry_run_config,
)


ROOT = Path(__file__).resolve().parents[1]


class Terminal(io.StringIO):
    def isatty(self):
        return True


class Reconfigurable:
    def __init__(self):
        self.calls = []

    def reconfigure(self, **kwargs):
        self.calls.append(kwargs)


class ConsolePauseTests(unittest.TestCase):
    def test_utf8_stdio_handles_redirected_chinese_paths(self):
        streams = {name: Reconfigurable() for name in ("stdin", "stdout", "stderr")}
        with patch.object(console_support.sys, "stdin", streams["stdin"]), patch.object(
            console_support.sys, "stdout", streams["stdout"]
        ), patch.object(console_support.sys, "stderr", streams["stderr"]):
            console_support.configure_utf8_stdio()
        for stream in streams.values():
            self.assertEqual(
                stream.calls, [{"encoding": "utf-8", "errors": "replace"}]
            )

    def test_pauses_only_when_both_streams_are_a_terminal(self):
        with patch.object(console_support.sys, "stdin", Terminal()), patch.object(
            console_support.sys, "stdout", Terminal()
        ), patch.dict(os.environ, {}, clear=True), patch(
            "builtins.input", return_value=""
        ) as prompt:
            console_support.pause_if_interactive()
        prompt.assert_called_once()
        self.assertIn("按 Enter", prompt.call_args.args[0])

        with patch.object(console_support.sys, "stdin", io.StringIO()), patch.object(
            console_support.sys, "stdout", io.StringIO()
        ), patch("builtins.input") as prompt:
            console_support.pause_if_interactive()
        prompt.assert_not_called()

        with patch.object(console_support.sys, "stdin", Terminal()), patch.object(
            console_support.sys, "stdout", Terminal()
        ), patch.dict(os.environ, {"UTAU_RECLIST_NO_PAUSE": "1"}), patch(
            "builtins.input"
        ) as prompt:
            console_support.pause_if_interactive()
        prompt.assert_not_called()

    def test_eof_and_ctrl_c_do_not_replace_the_real_exit_code(self):
        for error in (EOFError, KeyboardInterrupt):
            with self.subTest(error=error.__name__), patch.object(
                console_support.sys, "stdin", Terminal()
            ), patch.object(
                console_support.sys, "stdout", Terminal()
            ), patch.dict(
                os.environ, {}, clear=True
            ), patch(
                "builtins.input", side_effect=error
            ):
                console_support.pause_if_interactive()


class FrozenEntryTests(unittest.TestCase):
    def test_check_entry_delegates_then_pauses(self):
        with patch("check_presamp.main", return_value=2) as run, patch.object(
            entry_check_presamp, "pause_if_interactive"
        ) as pause, patch.object(entry_check_presamp, "configure_utf8_stdio") as configure:
            self.assertEqual(entry_check_presamp.main(), 2)
        run.assert_called_once_with()
        pause.assert_called_once_with()
        configure.assert_called_once_with()

    def test_generate_entry_delegates_then_pauses(self):
        with patch("run_config.main", return_value=7) as run, patch.object(
            entry_run_config, "pause_if_interactive"
        ) as pause, patch.object(entry_run_config, "configure_utf8_stdio") as configure:
            self.assertEqual(entry_run_config.main(), 7)
        run.assert_called_once_with()
        pause.assert_called_once_with()
        configure.assert_called_once_with()


class ReleaseAssetTests(unittest.TestCase):
    def test_version_and_tracked_default_template_agree(self):
        from windows_packaging import __version__

        self.assertEqual((ROOT / "VERSION").read_text(encoding="utf-8").strip(), __version__)
        self.assertTrue((ROOT / "windows_packaging" / "app.ico").is_file())
        self.assertIn(
            "按配置生成.exe",
            (ROOT / "windows_packaging" / "打包版使用说明.txt").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
