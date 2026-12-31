#!/usr/bin/env python3
"""Command-line entry point for the refactored CVVC reclist generator."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from reclist_optimizer import (
    GenerationConfig,
    PresampError,
    generate_reclist,
    load_presamp,
    split_exclusion_rules,
)
from reclist_optimizer.pipeline import write_generation_outputs
from reclist_optimizer.solver import read_base_reclist


ROOT = Path(__file__).resolve().parent
PRESETS = {
    "simplified": ROOT / "risku简化版presamp.ini",
    "optimized": ROOT / "risku优化版presamp.ini",
}


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="生成覆盖可验证、录音行更紧凑的 CVVC Reclist.txt 与 oto.ini。",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--preset",
        choices=sorted(PRESETS),
        default="simplified",
        help="内置 presamp 配置（默认 simplified）。",
    )
    source.add_argument("--presamp", type=Path, help="自定义 presamp.ini 路径。")
    parser.add_argument(
        "--vv",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="生成逐对 VV 衔接（如 a ai）；默认 --no-vv，不生成逐对 VV，改用 VV=纯元音列表=0 兜底组。",
    )
    parser.add_argument("--length", type=int, default=8, help="每行最多包含的音素数（含 R），默认 8。")
    parser.add_argument("--base", type=Path, help="可选：已有基础录音表，原样保留在前部并只补缺失项。")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "output", help="输出目录（默认 ./output）。")
    parser.add_argument(
        "--order",
        choices=["random", "vowel", "consonant"],
        default="random",
        help="排列模式：random 乱序、vowel 按 [VOWEL] 顺序、consonant 按 [CONSONANT] 顺序，默认 random。",
    )
    parser.add_argument("--cover-start-cv", action="store_true", help="可选：强制补齐所有 -CV 开头别名（会增加行数）。")
    parser.add_argument("--cover-end-cv", action="store_true", help="可选：强制补齐所有非纯元音的 CV_R 结尾别名（会增加行数）。")
    parser.add_argument(
        "--end-cvr-as-cv",
        "--treat-end-cvr-as-cv",
        dest="end_cvr_as_cv",
        action=argparse.BooleanOptionalAction,
        default=False,
        help=(
            "是否把行尾 CVR 当普通 CV：开启后行尾直接生成普通 CV 别名，"
            "不再生成 CV_R（CVR）；默认关闭。不能与 --cover-end-cv 同时开启。"
        ),
    )
    parser.add_argument("--restarts", type=int, default=24, help="启发式搜索的独立尝试次数（默认 24）。")
    parser.add_argument("--seed", type=int, default=20261226, help="随机种子，固定后结果可复现。")
    parser.add_argument(
        "--exclude-vc",
        action="append",
        default=[],
        metavar="规则",
        help=(
            "不要求、也不输出指定的 VC/VV 衔接；可重复，或在一项中用逗号分隔。"
            "写法：V:元音名、C:辅音组名，或直接写「元音名 辅音组名」（也可用 = 分隔）。"
            "例：--exclude-vc V:aap --exclude-vc C:p --exclude-vc 'aap p'。"
        ),
    )
    parser.add_argument("--quiet", action="store_true", help="只输出错误信息。")
    return parser


def main(argv=None) -> int:
    start_time = time.perf_counter()
    args = make_parser().parse_args(argv)
    presamp_path = args.presamp if args.presamp is not None else PRESETS[args.preset]
    try:
        model = load_presamp(presamp_path, generate_vv=args.vv)
        base_rows = read_base_reclist(args.base, model) if args.base else None
        excluded_vc = split_exclusion_rules(args.exclude_vc)
        config = GenerationConfig(
            length=args.length,
            cover_start_cv=args.cover_start_cv,
            cover_end_cv=args.cover_end_cv,
            restarts=args.restarts,
            seed=args.seed,
            order=args.order,
            end_cvr_as_cv=args.end_cvr_as_cv,
            excluded_vc=excluded_vc,
        )
        result = generate_reclist(model, config, base_rows=base_rows)
        bundle = write_generation_outputs(
            model, result, args.output_dir, presamp_path, base_source=args.base
        )
        reclist_path = bundle.reclist_path
        oto_path = bundle.oto_path
        report_path = bundle.report_path
        effective_presamp_path = bundle.effective_presamp_path
        report = bundle.report
    except (PresampError, ValueError, OSError) as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        return 2

    if not args.quiet:
        rep = result.report
        print(f"已生成：{reclist_path}")
        print(f"已生成：{oto_path}")
        print(f"已生成：{report_path}")
        print(f"已生成：{effective_presamp_path}")
        if rep["vv_mode"] == "pairwise":
            print(f"VV 模式：生成逐对 VV 衔接（{len(rep['vv_tokens'])} 个纯元音）")
        else:
            print(
                f"VV 模式：不生成逐对 VV，加入兜底组 VV={','.join(rep['vv_tokens'])}；"
                "纯元音的 -V 开头仍为必保项"
            )
        if rep.get("end_cvr_as_cv"):
            print("结尾CVR：当普通CV使用，行尾直接生成普通 CV 别名，不再生成 CV_R/CVR")
        excluded = rep.get("excluded_vc", {})
        if excluded.get("pair_count"):
            print(
                f"排除VC/VV：{excluded['pair_count']} 个组合不再要求、不写入 oto.ini；"
                f"为覆盖普通 CV 等目标，录音行内必要时仍可能包含其中 "
                f"{excluded['incidental_pair_count']} 个相邻组合。"
            )
        print(
            f"录音行：{rep['total_rows']}（基础 {rep['base_rows']}，"
            f"本次生成 {rep['generated_rows']}；其中边界可选补行 {rep['optional_boundary_rows']}）"
        )
        reference = rep.get("mathematical_reference")
        if reference is not None:
            lower_bound = reference["rows_lower_bound"]
            print(
                f"数学最优参考：至少 {lower_bound} 行"
                f"（严格下界，实际最优可能更高；当前方案多 "
                f"{rep['total_rows'] - lower_bound} 行）"
            )
        else:
            print("数学最优参考：使用基础表时暂无适用的严格下界")
        cov = rep["coverage"]
        req = rep["required"]
        print(
            f"核心覆盖：普通CV {cov['plain_cv']}/{req['plain_cv']}，"
            f"VC+VV {cov['transitions_vc_vv']}/{req['transitions_vc_vv']}，"
            f"-C {cov['start_c']}/{req['start_c']}，"
            f"纯元音 -V {cov['pure_starts']}/{req['pure_starts']}，"
            f"VR {cov['vr']}/{req['vr']}"
        )
        print(
            f"边界别名：-CV {cov['start_cv']}，CV_R {cov['end_cv']}，"
            f"oto 唯一别名 {report['oto_entries']} 条"
        )
        utilization = report.get("utilization")
        if utilization:
            print(
                f"录音利用率：{utilization['useful_aliases']}/"
                f"{utilization['theoretical_capacity']} = "
                f"{utilization['utilization_percent']:.2f}%"
            )
        print(f"生成耗时：{time.perf_counter() - start_time:.2f} 秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
