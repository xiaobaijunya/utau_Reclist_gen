#!/usr/bin/env python3
"""读取文本配置并调用普通或 HiGHS 全局最优生成入口。"""

from __future__ import annotations

import sys
from pathlib import Path

from output_log import tee_output


ROOT = Path(__file__).resolve().parent


def default_config_path() -> Path:
    """Return the default config beside the script or the packaged EXE."""

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "生成配置.txt"
    return ROOT / "生成配置.txt"


DEFAULT_CONFIG = default_config_path()
PROMPT = "请输入配置文件路径（可直接拖入，回车默认 生成配置.txt）："


class ConfigError(ValueError):
    pass


DEFAULTS = {
    "preset": "simplified",
    "length": 8,
    "vv": "novv",
    "order": "random",
    "solver": "normal",
    "restarts": 24,
    "seed": 20261226,
    "cover_start_cv": False,
    "cover_end_cv": False,
    "end_cvr_as_cv": False,
    "excluded_vc": "",
    "time_limit": 120.0,
    "threads": 8,
    "output_dir": "output/config_run",
    "presamp": None,
    "base": None,
    "quiet": False,
    "milp_output": False,
}

KEY_ALIASES = {
    "preset": "preset",
    "预设": "preset",
    "presamp": "presamp",
    "presamp路径": "presamp",
    "预设文件": "presamp",
    "length": "length",
    "字数": "length",
    "每行字数": "length",
    "vv": "vv",
    "vv模式": "vv",
    "vv_mode": "vv",
    "order": "order",
    "顺序": "order",
    "排列顺序": "order",
    "solver": "solver",
    "算法": "solver",
    "restarts": "restarts",
    "搜索次数": "restarts",
    "重启次数": "restarts",
    "seed": "seed",
    "随机种子": "seed",
    "cover_start_cv": "cover_start_cv",
    "补齐开头cv": "cover_start_cv",
    "cover_end_cv": "cover_end_cv",
    "补齐结尾cvr": "cover_end_cv",
    "end_cvr_as_cv": "end_cvr_as_cv",
    "treat_end_cvr_as_cv": "end_cvr_as_cv",
    "结尾cvr当普通cv": "end_cvr_as_cv",
    "结尾cvr当cv": "end_cvr_as_cv",
    "结尾cvr算cv": "end_cvr_as_cv",
    "结尾cvr算作cv": "end_cvr_as_cv",
    "把结尾cvr看作cv": "end_cvr_as_cv",
    "把结尾cvr当作cv": "end_cvr_as_cv",
    "结尾cvr按cv处理": "end_cvr_as_cv",
    "exclude_vc": "excluded_vc",
    "excluded_vc": "excluded_vc",
    "排除vc": "excluded_vc",
    "排除vc衔接": "excluded_vc",
    "排除vc/vv": "excluded_vc",
    "排除vcvv": "excluded_vc",
    "排除过渡": "excluded_vc",
    "time_limit": "time_limit",
    "时间上限": "time_limit",
    "threads": "threads",
    "线程数": "threads",
    "output_dir": "output_dir",
    "输出目录": "output_dir",
    "base": "base",
    "基础表": "base",
    "quiet": "quiet",
    "静默": "quiet",
    "milp_output": "milp_output",
    "显示milp日志": "milp_output",
}


def _normalize_key(raw: str) -> str:
    return raw.strip().lower().replace("-", "_").replace(" ", "")


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ConfigError(f"无法解码配置文件：{path}")


def _value(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'", "“", "”"):
        text = text[1:-1].strip()
    return text


def _parse_bool(value: str, line: int) -> bool:
    text = value.strip().lower()
    if text in {"true", "1", "yes", "on", "是", "开启", "打开"}:
        return True
    if text in {"false", "0", "no", "off", "否", "关闭", "不"}:
        return False
    raise ConfigError(f"第 {line} 行：布尔值应为 true/false、1/0、on/off、是/否。")


def _parse_int(value: str, name: str, line: int) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise ConfigError(f"第 {line} 行：{name} 必须是整数，当前为 {value!r}。") from exc


def _parse_float(value: str, name: str, line: int) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise ConfigError(f"第 {line} 行：{name} 必须是数字，当前为 {value!r}。") from exc


def _parse_preset(value: str, line: int) -> str:
    text = value.lower()
    if text in {"simplified", "简化版", "简化"}:
        return "simplified"
    if text in {"optimized", "优化版", "优化"}:
        return "optimized"
    raise ConfigError(f"第 {line} 行：预设只能是 simplified/optimized 或 简化版/优化版。")


def _parse_vv(value: str, line: int) -> str:
    text = value.lower()
    if text in {"vv", "生成", "逐对vv", "开启", "on", "true", "1"}:
        return "vv"
    if text in {"novv", "no_vv", "不生成", "关闭", "off", "false", "0"}:
        return "novv"
    raise ConfigError(f"第 {line} 行：VV模式只能是 vv 或 novv（也可写 生成/不生成）。")


def _parse_order(value: str, line: int) -> str:
    text = value.lower()
    if text in {"random", "乱序"}:
        return "random"
    if text in {"vowel", "vowel顺序", "按vowel顺序"}:
        return "vowel"
    if text in {"consonant", "consonant顺序", "按consonant顺序"}:
        return "consonant"
    raise ConfigError(f"第 {line} 行：顺序只能是 random / vowel / consonant。")


def _parse_solver(value: str, line: int) -> str:
    text = value.lower()
    if text in {"normal", "普通", "普通算法"}:
        return "normal"
    if text in {"global", "optimal", "最优", "全局最优", "higgs", "highs"}:
        return "global"
    raise ConfigError(f"第 {line} 行：算法只能是 normal 或 global。")


def read_config(path: str | Path) -> dict:
    config_path = Path(path).expanduser().resolve()
    if not config_path.is_file():
        raise ConfigError(f"找不到配置文件：{config_path}")
    text = _read_text(config_path)
    result = dict(DEFAULTS)
    seen: set[str] = set()
    for line_number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(("#", ";", "//")):
            continue
        if line.startswith("[") and line.endswith("]"):
            continue
        if "=" in line:
            raw_key, raw_value = line.split("=", 1)
        elif "：" in line:
            raw_key, raw_value = line.split("：", 1)
        else:
            raise ConfigError(f"第 {line_number} 行缺少等号：{line}")
        key = KEY_ALIASES.get(_normalize_key(raw_key))
        if key is None:
            raise ConfigError(f"第 {line_number} 行：未知配置项 {raw_key.strip()!r}。")
        if key in seen:
            raise ConfigError(f"第 {line_number} 行：配置项 {raw_key.strip()!r} 重复。")
        seen.add(key)
        value = _value(raw_value)
        if key == "preset":
            result[key] = _parse_preset(value, line_number)
        elif key == "vv":
            result[key] = _parse_vv(value, line_number)
        elif key == "order":
            result[key] = _parse_order(value, line_number)
        elif key == "solver":
            result[key] = _parse_solver(value, line_number)
        elif key in {
            "cover_start_cv",
            "cover_end_cv",
            "end_cvr_as_cv",
            "quiet",
            "milp_output",
        }:
            result[key] = _parse_bool(value, line_number)
        elif key in {"length", "restarts", "seed", "threads"}:
            result[key] = _parse_int(value, key, line_number)
        elif key == "time_limit":
            result[key] = _parse_float(value, key, line_number)
        elif key in {"presamp", "base", "excluded_vc"}:
            result[key] = value or None
        else:
            result[key] = value

    if not 3 <= result["length"] <= 10:
        raise ConfigError("字数必须在 3～10 之间。")
    if result["restarts"] < 1:
        raise ConfigError("搜索次数至少为 1。")
    if result["threads"] < 1:
        raise ConfigError("线程数至少为 1。")
    if result["time_limit"] <= 0:
        raise ConfigError("时间上限必须大于 0。")
    if result["end_cvr_as_cv"] and result["cover_end_cv"]:
        raise ConfigError(
            "“结尾CVR当普通CV”与“补齐结尾CVR”不能同时设为 true："
            "前者不再生成 CVR，后者要求补齐 CVR。"
        )
    if result["solver"] == "global" and (result["cover_start_cv"] or result["cover_end_cv"] or result["base"]):
        raise ConfigError("全局最优路径不支持补齐CV、补齐CVR或基础表。")

    base_dir = config_path.parent
    output_dir = Path(result["output_dir"]).expanduser()
    if not output_dir.is_absolute():
        output_dir = base_dir / output_dir
    result["output_dir"] = str(output_dir.resolve())
    for key in ("presamp", "base"):
        if result[key]:
            candidate = Path(result[key]).expanduser()
            if not candidate.is_absolute():
                candidate = base_dir / candidate
            result[key] = str(candidate.resolve())
    result["_config_path"] = str(config_path)
    return result


def build_arguments(config: dict) -> list[str]:
    args = [
        "--length", str(config["length"]),
        "--order", config["order"],
        "--output-dir", config["output_dir"],
        "--restarts", str(config["restarts"]),
        "--seed", str(config["seed"]),
        "--vv" if config["vv"] == "vv" else "--no-vv",
    ]
    if config["presamp"]:
        args += ["--presamp", config["presamp"]]
    else:
        args += ["--preset", config["preset"]]
    if config["quiet"]:
        args.append("--quiet")
    if config["end_cvr_as_cv"]:
        args.append("--end-cvr-as-cv")
    if config["excluded_vc"]:
        args += ["--exclude-vc", config["excluded_vc"]]
    if config["solver"] == "normal":
        if config["cover_start_cv"]:
            args.append("--cover-start-cv")
        if config["cover_end_cv"]:
            args.append("--cover-end-cv")
        if config["base"]:
            args += ["--base", config["base"]]
    else:
        args += [
            "--time-limit", str(config["time_limit"]),
            "--threads", str(config["threads"]),
        ]
        if config["milp_output"]:
            args.append("--milp-output")
    return args


def choose_config_path(argv: list[str]) -> str:
    if argv:
        return argv[0]
    config_name = str(DEFAULT_CONFIG)
    if sys.stdin is None:
        return config_name
    try:
        interactive = sys.stdin.isatty()
    except (OSError, ValueError):
        interactive = False
    if not interactive:
        return config_name
    try:
        entered = input(PROMPT).strip()
    except EOFError:
        entered = ""
    except KeyboardInterrupt:
        print()
        raise
    return _value(entered) or config_name


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        config_name = choose_config_path(argv)
    except KeyboardInterrupt:
        return 130
    try:
        config = read_config(config_name)
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    args = build_arguments(config)
    log_path = Path(config["output_dir"]) / "log.txt"
    try:
        with tee_output(log_path):
            if not config["quiet"]:
                print(f"读取配置：{config['_config_path']}")
                print(
                    f"预设={config['preset']}  字数={config['length']}  VV={config['vv']}  "
                    f"顺序={config['order']}  算法={config['solver']}"
                )
                print(f"输出目录：{config['output_dir']}")
                print(f"运行日志：{log_path}")
                if config["end_cvr_as_cv"]:
                    print("结尾CVR：当普通CV使用，行尾直接生成普通 CV 别名，不再生成 CV_R/CVR")
                if config["excluded_vc"]:
                    print(f"排除VC/VV：{config['excluded_vc']}")
                if config["solver"] == "global":
                    print(
                        f"求解上限：{config['time_limit']:g} 秒，"
                        f"线程：{config['threads']}"
                    )
                print("-" * 64)
            try:
                if config["solver"] == "normal":
                    from generate_reclist import main as generator_main
                else:
                    from generate_global_opt import main as generator_main
                return generator_main(args)
            except (ImportError, OSError, ValueError) as exc:
                print(f"生成失败：{exc}", file=sys.stderr)
                return 2
    except OSError as exc:
        print(f"生成失败：无法创建日志文件 {log_path}：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
