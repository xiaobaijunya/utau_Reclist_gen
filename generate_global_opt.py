#!/usr/bin/env python3
"""New global-optimization path: HiGHS MILP with a verified reclist reconstruction."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from generate_reclist import PRESETS, make_parser
from global_opt import solve_global_milp
from reclist_optimizer import (
    GenerationConfig,
    PresampError,
    load_presamp,
    split_exclusion_rules,
)
from reclist_optimizer.pipeline import write_generation_outputs


def main(argv=None) -> int:
    start_time = time.perf_counter()
    parser = make_parser()
    parser.description = (
        "全局最优路径：用 HiGHS 求解分层整数流 MILP；返回可行录音表和严格对偶下界。"
        "仅在求解器给出 kOptimal 时标记 proven_optimal。"
    )
    parser.add_argument("--time-limit", type=float, default=120.0, help="MILP 时间上限（秒），默认 120。")
    parser.add_argument("--threads", type=int, default=8, help="HiGHS 线程数，默认 8。")
    parser.add_argument("--milp-output", action="store_true", help="显示 HiGHS 求解日志。")
    args = parser.parse_args(argv)
    if args.cover_start_cv or args.cover_end_cv or args.base:
        print("生成失败：全局 MILP 路径当前只支持默认核心覆盖、无基础表。", file=sys.stderr)
        return 2
    presamp_path = args.presamp if args.presamp is not None else PRESETS[args.preset]
    try:
        model = load_presamp(presamp_path, generate_vv=args.vv)
        excluded_vc = split_exclusion_rules(args.exclude_vc)
        config = GenerationConfig(
            length=args.length,
            restarts=args.restarts,
            seed=args.seed,
            order=args.order,
            end_cvr_as_cv=args.end_cvr_as_cv,
            excluded_vc=excluded_vc,
        )
        solved = solve_global_milp(
            model,
            config,
            time_limit=args.time_limit,
            threads=args.threads,
            output_flag=args.milp_output,
        )
        bundle = write_generation_outputs(
            model, solved.result, args.output_dir, presamp_path
        )
    except (PresampError, ValueError, OSError, RuntimeError, ImportError) as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        return 2

    if not args.quiet:
        report = bundle.report
        print(f"求解状态：{solved.status}；证明全局最优：{'是' if solved.proven_optimal else '否'}")
        if config.end_cvr_as_cv:
            print("结尾CVR：当普通CV使用，行尾直接生成普通 CV 别名，不再生成 CV_R/CVR")
        excluded = report.get("excluded_vc", {})
        if excluded.get("pair_count"):
            print(
                f"排除VC/VV：{excluded['pair_count']} 个组合不再要求、不写入 oto.ini；"
                f"为覆盖普通 CV 等目标，录音行内必要时仍可能包含其中 "
                f"{excluded['incidental_pair_count']} 个相邻组合。"
            )
        print(
            f"普通算法：{solved.normal_rows} 行 -> MILP 可行解：{report['total_rows']} 行"
            f"（节省 {solved.rows_saved} 行）"
        )
        print(
            f"行数下界：{solved.total_dual_row_bound}；剩余差距："
            f"{report['total_rows'] - solved.total_dual_row_bound} 行"
        )
        print(f"求解时间：{solved.solve_seconds:.2f} 秒；MILP 节点：{solved.mip_nodes}；gap：{solved.mip_gap}")
        print(f"已生成：{bundle.reclist_path}")
        print(f"已生成：{bundle.oto_path}")
        print(f"已生成：{bundle.report_path}")
        util = report.get("utilization")
        if util:
            print(f"利用率：{util['utilization_percent']:.2f}%")
        print(f"生成耗时：{time.perf_counter() - start_time:.2f} 秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
