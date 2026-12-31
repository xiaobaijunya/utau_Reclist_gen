import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run_config


ROOT = Path(__file__).resolve().parents[1]


class InteractiveInput(io.StringIO):
    def isatty(self):
        return True


class ConfigRunnerTests(unittest.TestCase):
    def test_batch_wrapper_is_ascii_crlf_for_cmd(self):
        for path in ROOT.glob("*.bat"):
            with self.subTest(path=path.name):
                data = path.read_bytes()
                self.assertTrue(data.isascii())
                self.assertTrue(data.startswith(b"@echo off\r\n"))
                self.assertEqual(data.count(b"\r\n"), data.count(b"\n"))
                self.assertEqual(data.count(b"\r\n"), data.count(b"\r"))
        data = (ROOT / "按配置生成.bat").read_bytes()
        self.assertIn(b'python -X utf8 "%~dp0run_config.py" %*', data)
        self.assertIn(b"\r\npause\r\n", data)

    def test_interactive_config_path(self):
        stdin = InteractiveInput()
        with patch.object(run_config.sys, "stdin", stdin):
            with patch("builtins.input", return_value=' "D:\\配置 文件夹\\测试.txt" '):
                self.assertEqual(
                    run_config.choose_config_path([]),
                    "D:\\配置 文件夹\\测试.txt",
                )
            with patch("builtins.input", return_value="  "):
                self.assertEqual(
                    run_config.choose_config_path([]),
                    str(run_config.DEFAULT_CONFIG),
                )
            with patch("builtins.input", side_effect=EOFError):
                self.assertEqual(
                    run_config.choose_config_path([]),
                    str(run_config.DEFAULT_CONFIG),
                )
        self.assertEqual(run_config.choose_config_path(["other.txt"]), "other.txt")

    def test_sample_config_defaults(self):
        # The tracked release template is stable; the checkout's own
        # 生成配置.txt is intentionally editable by the user.
        cfg = run_config.read_config(ROOT / "windows_packaging" / "default_config.txt")
        self.assertEqual(cfg["preset"], "simplified")
        self.assertEqual(cfg["length"], 8)
        self.assertEqual(cfg["vv"], "novv")
        self.assertIn(cfg["order"], {"random", "vowel", "consonant"})
        self.assertEqual(cfg["solver"], "normal")
        self.assertGreaterEqual(cfg["restarts"], 1)
        self.assertTrue(cfg["output_dir"].endswith("output\\cli_generated"))
        args = run_config.build_arguments(cfg)
        self.assertIn(str(cfg["restarts"]), args)
        self.assertIn("--no-vv", args)
        self.assertIn("--preset", args)
        self.assertIn(cfg["order"], args)
        self.assertNotIn("--time-limit", args)
        self.assertFalse(cfg["end_cvr_as_cv"])
        self.assertNotIn("--end-cvr-as-cv", args)

    def test_frozen_default_config_sits_beside_the_exe(self):
        fake_exe = Path(tempfile.gettempdir()) / "发给别人的文件夹" / "按配置生成.exe"
        with patch.object(run_config.sys, "frozen", True, create=True), patch.object(
            run_config.sys, "executable", str(fake_exe)
        ):
            self.assertEqual(
                run_config.default_config_path(),
                fake_exe.parent.resolve() / "生成配置.txt",
            )
        self.assertEqual(
            run_config.default_config_path(), ROOT / "生成配置.txt"
        )

    def test_global_config_and_validation(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            base = Path(tmp)
            path = base / "global.txt"
            path.write_text(
                "\n".join(
                    [
                        "[生成配置]",
                        "预设 = 优化版",
                        "字数 = 3",
                        "VV模式 = 生成",
                        "排列顺序 = vowel",
                        "算法 = 全局最优",
                        "时间上限 = 30",
                        "线程数 = 4",
                        "输出目录 = out_global",
                        "静默 = true",
                    ]
                ),
                encoding="utf-8",
            )
            cfg = run_config.read_config(path)
            self.assertEqual(cfg["preset"], "optimized")
            self.assertEqual(cfg["vv"], "vv")
            self.assertEqual(cfg["order"], "vowel")
            self.assertEqual(cfg["solver"], "global")
            self.assertEqual(cfg["output_dir"], str((base / "out_global").resolve()))
            args = run_config.build_arguments(cfg)
            self.assertIn("--vv", args)
            self.assertIn("--time-limit", args)
            self.assertIn("--threads", args)
            self.assertIn("--quiet", args)

            bad = base / "bad.txt"
            bad.write_text(
                "算法 = global\n补齐开头CV = true\n", encoding="utf-8"
            )
            with self.assertRaises(run_config.ConfigError):
                run_config.read_config(bad)

    def test_end_cvr_as_cv_config_runs_end_to_end(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            base = Path(tmp)
            path = base / "end_cv.txt"
            path.write_text(
                "\n".join(
                    [
                        "预设 = simplified",
                        "字数 = 3",
                        "VV模式 = novv",
                        "排列顺序 = random",
                        "算法 = normal",
                        "搜索次数 = 2",
                        "结尾CVR当普通CV = true",
                        "输出目录 = end_out",
                    ]
                ),
                encoding="utf-8",
            )
            cfg = run_config.read_config(path)
            self.assertTrue(cfg["end_cvr_as_cv"])
            self.assertIn("--end-cvr-as-cv", run_config.build_arguments(cfg))

            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                code = run_config.main([str(path)])
            self.assertEqual(code, 0, output.getvalue())
            folder = base / "end_out"
            report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
            self.assertTrue(report["end_cvr_as_cv"])
            self.assertEqual(report["coverage"]["end_cv"], 0)
            self.assertEqual(report["coverage"]["plain_cv"], report["required"]["plain_cv"])
            aliases = [
                line.split("=", 1)[1].rsplit(",", 1)[0]
                for line in (folder / "oto.ini").read_text(encoding="utf-8").splitlines()
            ]
            self.assertFalse(any(alias.endswith("_R") for alias in aliases))
            self.assertIn("结尾CVR：当普通CV使用", output.getvalue())
            self.assertIn("CV_R 0", output.getvalue())

    def test_end_cvr_as_cv_config_aliases_and_conflicts(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            base = Path(tmp)
            for index, key in enumerate(
                ("结尾CVR当普通CV", "把结尾CVR看作CV", "end_cvr_as_cv")
            ):
                path = base / f"alias_{index}.txt"
                path.write_text(f"{key} = true\n", encoding="utf-8")
                cfg = run_config.read_config(path)
                self.assertTrue(cfg["end_cvr_as_cv"])

            conflict = base / "conflict.txt"
            conflict.write_text(
                "结尾CVR当普通CV = true\n补齐结尾CVR = true\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(run_config.ConfigError, "不能同时"):
                run_config.read_config(conflict)

            global_path = base / "global.txt"
            global_path.write_text(
                "\n".join(
                    [
                        "算法 = global",
                        "结尾CVR当普通CV = true",
                        "时间上限 = 30",
                    ]
                ),
                encoding="utf-8",
            )
            global_cfg = run_config.read_config(global_path)
            self.assertIn("--end-cvr-as-cv", run_config.build_arguments(global_cfg))

    def test_excluded_vc_config_aliases_and_end_to_end(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            base = Path(tmp)
            presamp = base / "tiny.ini"
            presamp.write_text(
                "\n".join(
                    [
                        "[VOWEL]",
                        "aap=aap=ba,ca,pa=100",
                        "i=i=i,bi=100",
                        "[CONSONANT]",
                        "b=ba,bi=0",
                        "p=pa=0",
                        "c=ca=0",
                    ]
                ),
                encoding="utf-8",
            )
            for index, key in enumerate(
                ("排除VC", "排除VC衔接", "排除VC/VV", "exclude_vc")
            ):
                path = base / f"alias_{index}.txt"
                path.write_text(f"{key} = V:aap, C:p\n", encoding="utf-8")
                cfg = run_config.read_config(path)
                self.assertEqual(cfg["excluded_vc"], "V:aap, C:p")
                args = run_config.build_arguments(cfg)
                self.assertIn("--exclude-vc", args)
                self.assertEqual(
                    args[args.index("--exclude-vc") + 1], "V:aap, C:p"
                )

            path = base / "exclude_run.txt"
            path.write_text(
                "\n".join(
                    [
                        "预设文件 = tiny.ini",
                        "字数 = 4",
                        "VV模式 = novv",
                        "排列顺序 = random",
                        "算法 = normal",
                        "搜索次数 = 8",
                        "排除VC = V:aap, C:p",
                        "输出目录 = excluded_out",
                        "静默 = true",
                    ]
                ),
                encoding="utf-8",
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                code = run_config.main([str(path)])
            self.assertEqual(code, 0, output.getvalue())
            folder = base / "excluded_out"
            report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["excluded_vc"]["rules"], ["V:aap", "C:p"])
            self.assertEqual(report["excluded_vc"]["pair_count"], 5)
            self.assertEqual(report["required"]["transitions_vc_vv"], 3)
            self.assertEqual(report["coverage"]["plain_cv"], 5)
            aliases = {
                line.split("=", 1)[1].split(",", 1)[0]
                for line in (folder / "oto.ini").read_text(encoding="utf-8").splitlines()
            }
            for alias in ("aap b", "aap p", "aap c", "aap VV", "i p"):
                self.assertNotIn(alias, aliases)
            for token in ("ba", "ca", "pa", "bi", "i"):
                self.assertIn(token, aliases)

    def test_normal_config_runs_end_to_end(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            base = Path(tmp)
            path = base / "small.txt"
            path.write_text(
                "\n".join(
                    [
                        "预设 = simplified",
                        "字数 = 3",
                        "VV模式 = novv",
                        "排列顺序 = random",
                        "算法 = normal",
                        "搜索次数 = 2",
                        "输出目录 = gen_out",
                        "静默 = false",
                    ]
                ),
                encoding="utf-8",
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                code = run_config.main([str(path)])
            self.assertEqual(code, 0, output.getvalue())
            folder = base / "gen_out"
            report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["total_rows"], len((folder / "Reclist.txt").read_text(encoding="utf-8").splitlines()))
            self.assertEqual(report["coverage"]["pure_starts"], 12)
            self.assertGreater(report["oto_entries"], 0)
            self.assertEqual(report["mathematical_reference"]["rows_lower_bound"], 405)
            text = output.getvalue()
            self.assertIn("数学最优参考：至少 405 行（严格下界", text)
            self.assertRegex(text, r"生成耗时：\d+\.\d{2} 秒")
            log_path = folder / "log.txt"
            self.assertTrue(log_path.is_file())
            log_text = log_path.read_text(encoding="utf-8")
            self.assertEqual(log_text, text)
            self.assertIn(f"运行日志：{log_path}", log_text)
            self.assertIn("已生成：", log_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
