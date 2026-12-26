#!/usr/bin/env python3
"""Full chain: check presamp -> generate core reclists -> write utilization stats."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import check_presamp
from reclist_optimizer import (
    GenerationConfig,
    PresampError,
    generate_reclist,
    load_presamp,
    write_generation_outputs,
)


ROOT = Path(__file__).resolve().parent
PRESETS = {
    "simplified": ("简化版", ROOT / "risku简化版presamp.ini"),
    "optimized": ("优化版", ROOT / "risku优化版presamp.ini"),
}
MODES = {"vv": True, "novv": False}
ORDERS = {
    "random": ("乱序", ""),
    "vowel": ("VOWEL 顺序", "_vowel"),
    "consonant": ("CONSONANT 顺序", "_consonant"),
}


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="检查 presamp 后批量生成 3-10 字的 VV/noVV 录音表并统计利用率。",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "录音表全集",
        help="批量产物根目录（默认：项目内 录音表全集）。",
    )
    parser.add_argument(
        "--lengths",
        nargs="+",
        type=int,
        default=list(range(3, 11)),
        help="要生成的字数列表（默认：3 到 10）。",
    )
    parser.add_argument(
        "--modes",
        nargs="+",
        choices=list(MODES),
        default=["vv", "novv"],
        help="VV 模式列表（默认：vv novv）。",
    )
    parser.add_argument(
        "--orders",
        nargs="+",
        choices=list(ORDERS),
        default=["random"],
        help="排列模式列表：random 乱序、vowel 按 VOWEL 顺序、consonant 按 CONSONANT 顺序；默认 random。",
    )
    parser.add_argument(
        "--presets",
        nargs="+",
        choices=list(PRESETS),
        default=["simplified", "optimized"],
        help="要生成的预设（默认：simplified optimized）。",
    )
    parser.add_argument("--restarts", type=int, default=24, help="每个配置的启发式尝试次数，默认 24。")
    parser.add_argument("--seed", type=int, default=20261226, help="随机种子，默认 20261226。")
    parser.add_argument("--quiet", action="store_true", help="不打印逐项生成进度。")
    return parser


def _check_presamp_for_preset(preset_key: str) -> tuple[dict, str]:
    label, path = PRESETS[preset_key]
    text, encoding = check_presamp.read_presamp_file(path)
    result = check_presamp.analyze_presamp(text)
    if not result.readable:
        details = result.vowel.issues + result.consonant.issues
        raise PresampError(f"{label} presamp 预检查失败：{'；'.join(details)}")
    summary = {
        "preset": preset_key,
        "label": label,
        "path": str(path),
        "encoding": encoding,
        "readable": True,
        "vowel_lines": result.vowel.parsed_lines,
        "vowel_unique": len(result.vowel.unique_tokens),
        "consonant_lines": result.consonant.parsed_lines,
        "consonant_unique": len(result.consonant.unique_tokens),
        "only_vowel": result.only_vowel,
        "only_consonant": result.only_consonant,
        "vowel_duplicates": sorted(result.vowel.duplicates),
        "consonant_duplicates": sorted(result.consonant.duplicates),
    }
    return summary, text


def render_stats_markdown(records, checks, restarts, seed) -> str:
    present_orders = [
        order for order in ("random", "vowel", "consonant")
        if any(r["order"] == order for r in records)
    ]
    order_text = "、".join(f"`{order}`（{ORDERS[order][0]}）" for order in present_orders)
    naming_parts = []
    for order in present_orders:
        suffix = ORDERS[order][1]
        naming_parts.append(f"`3字vv{suffix}`、`3字novv{suffix}`")
    naming_text = "；".join(naming_parts)
    lines = [
        "# 录音表统计",
        "",
        "## 生成链路与口径",
        "",
        "本次批量生成先运行 presamp 检查，再按预设/字数/VV 模式生成核心录音表，最后从",
        "实际写出的 `oto.ini` 统计录音利用率。",
        "",
        "- 预设：简化版、优化版。",
        "- 字数：每行槽位数 3～10；两种 VV 模式：`vv`、`novv`。",
        f"- 本次统计包含顺序：{order_text}。"
        + (
            "`consonant`（按 [CONSONANT] 顺序）能力已提供，本次不生成。"
            if "consonant" not in present_orders
            else ""
        ),
        f"- 命名示例：{naming_text}。",
        f"- 每个配置：`--restarts {restarts}`，`--seed {seed}`。",
        "- 目录：`简化版/<名称>/`、`优化版/<名称>/`，各含 `Reclist.txt`、`oto.ini`、",
        "  `presamp_effective.ini`、`report.json`。",
        "",
        "### 利用率公式",
        "",
        "对每行 L 个普通音素（默认核心行不含显式 R），抛开 `-C` 和 `V R`，该行最多能生成：",
        "",
        "- L 条 CV 侧别名：开头 1 条 `-CV`、中间 L-2 条普通 CV、结尾 1 条 `CV_R`；",
        "- L-1 条 VC/VV 过渡。",
        "",
        "所以每行理论容量为 `L + (L-1) = 2L-1`。例如 8 字一行是 1 条 `-CV` + 7 条其余",
        "CV（含 `CV_R`）+ 7 条 VC/VV = 15 条。",
        "",
        "`理论容量 = 行数 × (2L-1)`。",
        "`实际计入利用的别名数 = oto 唯一别名总数 - 唯一 -C 别名数 - 唯一 V R 别名数`。",
        "`录音利用率 = 实际计入利用的别名数 ÷ 理论容量 × 100%`。",
        "",
        "去重后的重复别名不计入实际利用数；`-C` 与 `V R` 本身也不计入。",
        "",
        "### 顺序模式",
        "",
        "- `random`：全部由启发式随机补充。",
        "- `vowel`：先用 [VOWEL] 段的音素原始顺序整行排列（第一行从该段第一个拼音开始），",
        "  排到最后后才进入乱序补充阶段；不足一行的末尾用该段前面的音素补齐到 L 字。",
        "- `consonant`：先用 [CONSONANT] 段真实辅音组的音素原始顺序整行排列，之后进入乱序",
        "  补充；纯元音等不在 [CONSONANT] 的音素由补充阶段覆盖。本次统计不包含该模式。",
        "",
        "## presamp 预检查",
        "",
        "| 预设 | 编码 | [VOWEL] 行/去重音素 | [CONSONANT] 行/去重音素 | 仅 VOWEL | 仅 CONSONANT | VOWEL 重复 | CONSONANT 重复 | 结果 |",
        "|---|---|---:|---:|---:|---:|---|---|---|",
    ]
    for c in checks:
        lines.append(
            f"| {c['label']} | {c['encoding']} | {c['vowel_lines']} / {c['vowel_unique']} | "
            f"{c['consonant_lines']} / {c['consonant_unique']} | {len(c['only_vowel'])} | "
            f"{len(c['only_consonant'])} | {','.join(c['vowel_duplicates']) or '无'} | "
            f"{','.join(c['consonant_duplicates']) or '无'} | 通过 |"
        )
    lines.extend(["", "## 利用率明细", ""])

    for preset_key in ("simplified", "optimized"):
        subset = [r for r in records if r["preset"] == preset_key]
        if not subset:
            continue
        lines.extend(
            [
                f"### {subset[0]['preset_label']}",
                "",
                "| 名称 | 顺序 | 字数 | 行数 | oto 总数 | 利用率 | 实际计入 | 每行容量 | 理论容量 |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in subset:
            lines.append(
                f"| [{r['name']}]({r['preset_label']}/{r['name']}/Reclist.txt) | {r['order_label']} | {r['length']} | "
                f"{r['rows']} | {r['oto_total']} | {r['utilization_percent']:.2f}% | "
                f"{r['useful_aliases']} | {r['capacity_per_row']} | {r['theoretical_capacity']} |"
            )
        lines.append("")

    lines.extend(
        [
            "## 汇总",
            "",
            "| 预设 | 模式 | 顺序 | 配置数 | 总行数 | 平均利用率 | 最低利用率 | 最高利用率 |",
            "|---|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for preset_key in ("simplified", "optimized"):
        for mode in ("vv", "novv"):
            for order in ("random", "vowel", "consonant"):
                subset = [
                    r for r in records
                    if r["preset"] == preset_key and r["mode"] == mode and r["order"] == order
                ]
                if not subset:
                    continue
                utils = [r["utilization_percent"] for r in subset]
                lines.append(
                    f"| {subset[0]['preset_label']} | {mode} | {subset[0]['order_label']} | {len(subset)} | "
                    f"{sum(r['rows'] for r in subset)} | {sum(utils)/len(utils):.2f}% | "
                    f"{min(utils):.2f}% | {max(utils):.2f}% |"
                )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    lengths = sorted(set(args.lengths))
    modes = [mode for mode in ("vv", "novv") if mode in set(args.modes)]
    orders = [order for order in ("random", "vowel", "consonant") if order in set(args.orders)]
    presets = [key for key in ("simplified", "optimized") if key in set(args.presets)]
    if any(length < 3 for length in lengths):
        print("生成失败：字数至少为 3。", file=sys.stderr)
        return 2
    if args.restarts < 1:
        print("生成失败：--restarts 至少为 1。", file=sys.stderr)
        return 2

    output_root = args.output_dir.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    checks = []
    records = []
    try:
        for preset_key in presets:
            summary, _text = _check_presamp_for_preset(preset_key)
            checks.append(summary)
            if not args.quiet:
                print(
                    f"presamp 检查通过：{summary['label']} "
                    f"[VOWEL] {summary['vowel_lines']} 行 / {summary['vowel_unique']} 个，"
                    f"[CONSONANT] {summary['consonant_lines']} 行 / {summary['consonant_unique']} 个",
                    flush=True,
                )
            label, presamp_path = PRESETS[preset_key]
            for length in lengths:
                for mode in modes:
                    for order in orders:
                        generate_vv = MODES[mode]
                        model = load_presamp(presamp_path, generate_vv=generate_vv)
                        config = GenerationConfig(
                            length=length,
                            restarts=args.restarts,
                            seed=args.seed,
                            order=order,
                        )
                        result = generate_reclist(model, config)
                        order_label, suffix = ORDERS[order]
                        name = f"{length}字{mode}{suffix}"
                        folder = output_root / label / name
                        bundle = write_generation_outputs(
                            model, result, folder, presamp_path
                        )
                        util = bundle.report["utilization"]
                        if util is None:
                            raise AssertionError(f"{label}/{name} 不是无 R 的核心行，无法按 2L-1 计算。")
                        record = {
                            "preset": preset_key,
                            "preset_label": label,
                            "mode": mode,
                            "order": order,
                            "order_label": order_label,
                            "length": length,
                            "name": name,
                            "directory": str(folder.relative_to(output_root)).replace("\\", "/"),
                            "rows": util["rows"],
                            "oto_total": util["oto_total"],
                            "start_c_aliases": util["start_c_aliases"],
                            "vr_aliases": util["vr_aliases"],
                            "useful_aliases": util["useful_aliases"],
                            "capacity_per_row": util["capacity_per_row"],
                            "theoretical_capacity": util["theoretical_capacity"],
                            "utilization": util["utilization"],
                            "utilization_percent": util["utilization_percent"],
                            "coverage": bundle.report["coverage"],
                        }
                        records.append(record)
                        if not args.quiet:
                            print(
                                f"{label} {name}: {record['rows']} 行, oto {record['oto_total']}, "
                                f"计入 {record['useful_aliases']}/{record['theoretical_capacity']} = "
                                f"{record['utilization_percent']:.2f}%",
                                flush=True,
                            )
    except (PresampError, ValueError, OSError, AssertionError) as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        return 2

    stats_md = output_root / "录音表统计.md"
    stats_json = output_root / "录音表统计.json"
    stats_md.write_text(
        render_stats_markdown(records, checks, args.restarts, args.seed),
        encoding="utf-8",
        newline="\n",
    )
    stats_payload = {
        "restarts": args.restarts,
        "seed": args.seed,
        "lengths": lengths,
        "modes": modes,
        "orders": orders,
        "presets": presets,
        "presamp_checks": checks,
        "records": records,
    }
    with stats_json.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(stats_payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    if not args.quiet:
        print(f"统计报告：{stats_md}")
        print(f"机器可读统计：{stats_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
