"""Exact layered-flow MILP + flow-to-reclist reconstruction via HiGHS."""

from __future__ import annotations

import math
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "_vendor"
if VENDOR.is_dir() and str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))

import highspy
import numpy as np

from reclist_optimizer import GenerationConfig, scan_coverage
from reclist_optimizer.coverage import Coverage
from reclist_optimizer.exclusions import (
    build_exclusion_report,
    resolve_excluded_transitions,
)
from reclist_optimizer.presamp import PhonemeModel
from reclist_optimizer.solver import (
    GenerationResult,
    _core_is_complete,
    _greedy_attempt,
    _ordered_prefix_rows,
    _required_transitions,
)


@dataclass
class GlobalSolveResult:
    result: GenerationResult
    status: str
    proven_optimal: bool
    primal_suffix_rows: int
    dual_bound_suffix: float
    total_dual_row_bound: int
    normal_rows: int
    rows_saved: int
    solve_seconds: float
    mip_nodes: int
    mip_gap: float


def _heuristic_warm_start(
    model: PhonemeModel,
    config: GenerationConfig,
    prefix: list[list[str]],
    prefix_cov: Coverage,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
) -> list[list[str]]:
    """Return the best normal-heuristic supplement for a valid upper bound."""

    best: list[list[str]] | None = None
    for attempt in range(config.restarts):
        extra, complete, _missing = _greedy_attempt(
            model,
            config,
            prefix_cov,
            config.seed + attempt * 1_000_003,
            excluded_transitions,
        )
        if complete and (best is None or len(extra) < len(best)):
            best = extra
    if best is None:
        raise RuntimeError("普通启发式未能给出可行上界，无法为 MILP 热启动。")
    return best


def _build_model(
    model: PhonemeModel,
    length: int,
    prefix: list[list[str]],
    prefix_cov: Coverage,
    upper_suffix_rows: int,
    end_cvr_as_cv: bool = False,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
):
    V = list(model.vowels)
    vi = {v: i for i, v in enumerate(V)}
    C = list(model.classes)
    k = length - 1
    need_t = _required_transitions(model, excluded_transitions) - prefix_cov.transitions
    uncovered = [t for t in model.tokens if t not in prefix_cov.plain_cv]
    buckets = Counter((model.onset_of[t], model.token_vowel[t]) for t in uncovered)
    need_c = [g for g in model.actual_groups if g not in prefix_cov.start_c]
    need_p = [t for t in model.pure_tokens if t not in prefix_cov.start_cv]
    need_vr = [v for v in V if v not in prefix_cov.vr]
    avail = {
        c: sorted({model.token_vowel[t] for t in model.groups[c]}, key=vi.get)
        for c in C
    }
    cols: list[tuple] = []
    costs: list[float] = []

    def add_col(key: tuple, cost: float = 0.0) -> int:
        index = len(cols)
        cols.append(key)
        costs.append(cost)
        return index

    x: dict[tuple, int] = {}
    y: dict[tuple, int] = {}
    st: dict[str, int] = {}
    for s in range(k - 1):
        for v in V:
            for c in C:
                for w in avail[c]:
                    x[s, v, c, w] = add_col(("x", s, v, c, w), 1.0 if s == 0 else 0.0)
    for v in V:
        for c in C:
            for w in avail[c]:
                y[v, c, w] = add_col(("y", v, c, w))
    for t in model.tokens:
        st[t] = add_col(("st", t))

    rows: list[tuple[dict[int, float], float, float]] = []

    def add_row(coefs: dict[int, float] | list[tuple[int, float]], lo=-np.inf, hi=np.inf):
        if not isinstance(coefs, dict):
            merged: dict[int, float] = defaultdict(float)
            for index, value in coefs:
                merged[index] += value
            coefs = {j: v for j, v in merged.items() if abs(v) > 1e-12}
        rows.append((coefs, float(lo), float(hi)))

    # Flow conservation across transition layers.
    for s in range(1, k - 1):
        for v in V:
            co = defaultdict(float)
            for c in C:
                for w in avail[c]:
                    co[x[s, v, c, w]] += 1
            for u in V:
                for c in C:
                    if v in avail[c]:
                        co[x[s - 1, u, c, v]] -= 1
            add_row(co, 0, 0)
    # Last edge layer y has same source-state counts as incoming x layer.
    for v in V:
        co = defaultdict(float)
        for c in C:
            for w in avail[c]:
                co[y[v, c, w]] += 1
        for u in V:
            for c in C:
                if v in avail[c]:
                    co[x[k - 2, u, c, v]] -= 1
        add_row(co, 0, 0)
    # Start-token counts consume the rows starting at each vowel.
    for v in V:
        co = defaultdict(float)
        for t in model.tokens:
            if model.token_vowel[t] == v:
                co[st[t]] += 1
        for c in C:
            for w in avail[c]:
                co[x[0, v, c, w]] -= 1
        add_row(co, 0, 0)
    # Required transitions.
    for v, c in need_t:
        co = defaultdict(float)
        for s in range(k - 1):
            for w in avail[c]:
                co[x[s, v, c, w]] += 1
        for w in avail[c]:
            co[y[v, c, w]] += 1
        add_row(co, 1, np.inf)
    # Each uncovered ordinary CV needs an interior target token, plus a final
    # target token when ending CVRs are counted as ordinary CVs.
    for (c, w), count in buckets.items():
        co = defaultdict(float)
        for s in range(k - 1):
            for v in V:
                co[x[s, v, c, w]] += 1
        if end_cvr_as_cv:
            # The final token now produces a plain CV alias instead of CV_R.
            for v in V:
                co[y[v, c, w]] += 1
        add_row(co, count, np.inf)
    # Implicit ending R: last token vowel must cover each missing VR.
    for w in need_vr:
        co = defaultdict(float)
        for v in V:
            for c in C:
                if w in avail[c]:
                    co[y[v, c, w]] += 1
        add_row(co, 1, np.inf)
    # Mandatory pure-vowel -V starts and missing -C group starts.
    for t in need_p:
        add_row([(st[t], 1)], 1, np.inf)
    for g in need_c:
        add_row([(st[t], 1) for t in model.groups[g]], 1, np.inf)
    # Objective is total rows; cap it by the incumbent upper bound.
    add_row([(x[0, v, c, w], 1) for v in V for c in C for w in avail[c]], 0, upper_suffix_rows)
    return cols, costs, rows, (x, y, st), avail


def _warm_vector(cols, idx, model, suffix_rows, k):
    x, y, st = idx
    sol = np.zeros(len(cols), dtype=np.float64)
    for row in suffix_rows:
        sol[st[row[0]]] += 1
        for s in range(k - 1):
            a, b = row[s], row[s + 1]
            sol[x[s, model.token_vowel[a], model.onset_of[b], model.token_vowel[b]]] += 1
        a, b = row[k - 1], row[k]
        sol[y[model.token_vowel[a], model.onset_of[b], model.token_vowel[b]]] += 1
    return sol


def _run_highs(cols, costs, rows, sol0, upper, time_limit, threads, output_flag=False):
    n = len(cols)
    h = highspy.Highs()
    h.setOptionValue("output_flag", bool(output_flag))
    h.setOptionValue("time_limit", float(time_limit))
    h.setOptionValue("mip_rel_gap", 0.0)
    h.setOptionValue("mip_abs_gap", 0.0)
    h.setOptionValue("threads", int(threads))
    h.addVars(n, np.zeros(n), np.full(n, float(upper)))
    h.changeColsCost(n, np.arange(n, dtype=np.int32), np.array(costs, dtype=np.float64))
    h.changeColsIntegrality(
        n,
        np.arange(n, dtype=np.int32),
        np.full(n, highspy.HighsVarType.kInteger, dtype=np.uint8),
    )
    for co, lo, hi in rows:
        items = list(co.items())
        h.addRow(
            lo,
            hi,
            len(items),
            np.array([j for j, _ in items], dtype=np.int32),
            np.array([v for _, v in items], dtype=np.float64),
        )
    nz = np.nonzero(sol0)[0]
    h.setSolution(len(nz), nz.astype(np.int32), sol0[nz])
    h.run()
    info = h.getInfo()
    values = h.getSolution().col_value
    return h.getModelStatus(), h.getObjectiveValue(), info, values


def _reconstruct(
    model: PhonemeModel,
    prefix: list[list[str]],
    prefix_cov: Coverage,
    values,
    cols,
    idx,
    avail,
    length,
    end_cvr_as_cv: bool = False,
) -> list[list[str]]:
    x, _y, st = idx
    k = length - 1
    xc: dict[tuple, int] = {}
    yc: dict[tuple, int] = {}
    stc: dict[str, int] = {}
    for value, key in zip(values, cols):
        count = int(round(float(value)))
        if count <= 0:
            continue
        if key[0] == "x":
            xc[key[1:]] = count
        elif key[0] == "y":
            yc[key[1:]] = count
        else:
            stc[key[1]] = count
    total = sum(stc.values())
    if total <= 0:
        return list(prefix)
    # Start-token pools by vowel.
    start_pool: dict[str, list[str]] = defaultdict(list)
    for t in model.tokens:
        start_pool[model.token_vowel[t]].extend([t] * stc.get(t, 0))
    # Layered outgoing arc pools.
    xpool: list[dict[str, list[tuple[str, str]]]] = []
    for s in range(k - 1):
        layer = {v: [] for v in model.vowels}
        for v in model.vowels:
            for c in model.classes:
                for w in avail[c]:
                    layer[v].extend([(c, w)] * xc.get((s, v, c, w), 0))
        xpool.append(layer)
    ypool = {v: [] for v in model.vowels}
    for v in model.vowels:
        for c in model.classes:
            for w in avail[c]:
                ypool[v].extend([(c, w)] * yc.get((v, c, w), 0))

    # Consume starts and layered arcs to obtain one state-path per row.
    start_vowels: list[str] = []
    for v in model.vowels:
        start_vowels.extend([v] * len(start_pool[v]))
    if len(start_vowels) != total:
        raise RuntimeError("MILP 解的起始 token 总数与行数不一致。")
    paths: list[list[tuple[str, str]]] = []
    for start_v in start_vowels:
        cur = start_v
        path = []
        for s in range(k - 1):
            if not xpool[s][cur]:
                raise RuntimeError("MILP 流分解失败：中间层没有可用出边。")
            c, w = xpool[s][cur].pop()
            path.append((c, w))
            cur = w
        if not ypool[cur]:
            raise RuntimeError("MILP 流分解失败：最后一层没有可用出边。")
        path.append(ypool[cur].pop())
        paths.append(path)
    if any(v for layer in xpool for v in layer.values()) or any(ypool.values()):
        raise RuntimeError("MILP 流分解后仍有未消费边。")

    # Assign concrete tokens. First tokens follow st counts.
    rows = [[""] * length for _ in range(total)]
    for i, v in enumerate(start_vowels):
        rows[i][0] = start_pool[v].pop()
    # Bucket occurrences for interior positions (x layers).
    occurrences: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    for i, path in enumerate(paths):
        for s, (c, w) in enumerate(path[:-1]):
            occurrences[c, w].append((i, s + 1))
        c, w = path[-1]
        if end_cvr_as_cv:
            occurrences[c, w].append((i, length - 1))
        else:
            # Last token is only an ending CVR; choose any representative.
            rows[i][-1] = next(t for t in model.groups[c] if model.token_vowel[t] == w)
    for (c, w), spots in occurrences.items():
        bucket_tokens = [t for t in model.groups[c] if model.token_vowel[t] == w]
        needed = [t for t in bucket_tokens if t not in prefix_cov.plain_cv]
        if len(spots) < len(needed):
            raise RuntimeError("MILP 解的普通 CV 桶内出现次数不足。")
        assigned = list(needed)
        assigned.extend([bucket_tokens[0]] * (len(spots) - len(needed)))
        for (ri, pos), token in zip(spots, assigned):
            rows[ri][pos] = token
    if any("" in row for row in rows):
        raise RuntimeError("MILP 流分解产物存在未赋值槽位。")
    return list(prefix) + rows


def solve_global_milp(
    model: PhonemeModel,
    config: GenerationConfig,
    time_limit: float = 120.0,
    threads: int = 8,
    output_flag: bool = False,
) -> GlobalSolveResult:
    config.validate()
    if config.cover_start_cv or config.cover_end_cv:
        raise ValueError("MILP 全局路径当前只支持默认核心覆盖，不支持可选边界补行。")
    if config.order not in ("random", "vowel", "consonant"):
        raise ValueError("不支持 order。")
    start_time = time.perf_counter()
    end_cvr_as_cv = config.end_cvr_as_cv
    excluded_transitions = resolve_excluded_transitions(model, config.excluded_vc)
    prefix = [] if config.order == "random" else _ordered_prefix_rows(
        model,
        config,
        scan_coverage(
            [],
            model,
            end_cvr_as_cv=end_cvr_as_cv,
            excluded_transitions=excluded_transitions,
        ),
    )
    prefix_cov = scan_coverage(
        prefix,
        model,
        end_cvr_as_cv=end_cvr_as_cv,
        excluded_transitions=excluded_transitions,
    )
    suffix = _heuristic_warm_start(
        model, config, prefix, prefix_cov, excluded_transitions
    )
    normal_rows = len(prefix) + len(suffix)
    cols, costs, rows, idx, avail = _build_model(
        model,
        config.length,
        prefix,
        prefix_cov,
        len(suffix),
        end_cvr_as_cv=end_cvr_as_cv,
        excluded_transitions=excluded_transitions,
    )
    sol0 = _warm_vector(cols, idx, model, suffix, config.length - 1)
    status, objective, info, values = _run_highs(
        cols, costs, rows, sol0, len(suffix), time_limit, threads, output_flag
    )
    feasible = math.isfinite(objective)
    if feasible:
        primal = int(round(objective))
        if abs(objective - primal) > 1e-4 or primal > len(suffix):
            feasible = False
    if not feasible:
        final_rows = list(prefix) + suffix
        primal = len(suffix)
    else:
        final_rows = _reconstruct(
            model,
            prefix,
            prefix_cov,
            values,
            cols,
            idx,
            avail,
            config.length,
            end_cvr_as_cv=end_cvr_as_cv,
        )
        if len(final_rows) - len(prefix) != primal:
            raise RuntimeError("MILP 重建行数与求解目标不一致。")
    coverage = scan_coverage(
        final_rows,
        model,
        end_cvr_as_cv=end_cvr_as_cv,
        excluded_transitions=excluded_transitions,
    )
    if not _core_is_complete(model, coverage, excluded_transitions):
        raise RuntimeError("MILP 重建录音表未通过核心覆盖校验。")
    dual = float(info.mip_dual_bound)
    if not math.isfinite(dual):
        dual = 0.0
    dual_int = max(0, int(math.ceil(dual - 1e-7)))
    proven = status == highspy.HighsModelStatus.kOptimal and feasible
    report = {
        "length": config.length,
        "order": config.order,
        "solver": "highs_milp_global",
        "cover_start_cv": False,
        "cover_end_cv": False,
        "end_cvr_as_cv": end_cvr_as_cv,
        "restarts": config.restarts,
        "seed": config.seed,
        "normal_rows": normal_rows,
        "total_rows": len(final_rows),
        "base_rows": 0,
        "generated_rows": len(final_rows),
        "core_rows_including_base": len(final_rows),
        "optional_boundary_rows": 0,
        "rows_saved": normal_rows - len(final_rows),
        "milp_status": str(status),
        "proven_optimal": proven,
        "primal_suffix_rows": primal,
        "dual_bound_suffix": dual,
        "total_dual_row_bound": len(prefix) + dual_int,
        "solve_seconds": round(time.perf_counter() - start_time, 2),
        "mip_nodes": int(info.mip_node_count),
        "mip_gap": float(info.mip_gap),
        "excluded_vc": build_exclusion_report(
            model, config.excluded_vc, excluded_transitions, final_rows
        ),
        "required_transitions_vc_vv": len(
            _required_transitions(model, excluded_transitions)
        ),
        "transitions_before_exclusion": len(model.vowels) * len(model.classes),
        "coverage": {
            "plain_cv": len(coverage.plain_cv),
            "transitions_vc_vv": len(coverage.transitions),
            "start_c": len(coverage.start_c),
            "pure_starts": sum(1 for t in model.pure_tokens if t in coverage.start_cv),
            "vr": len(coverage.vr),
            "start_cv": len(coverage.start_cv),
            "end_cv": len(coverage.end_cv),
        },
    }
    result = GenerationResult(
        rows=final_rows,
        base_row_count=0,
        generated_row_count=len(final_rows),
        coverage=coverage,
        report=report,
        excluded_transitions=excluded_transitions,
    )
    return GlobalSolveResult(
        result=result,
        status=str(status),
        proven_optimal=proven,
        primal_suffix_rows=primal,
        dual_bound_suffix=dual,
        total_dual_row_bound=len(prefix) + dual_int,
        normal_rows=normal_rows,
        rows_saved=normal_rows - len(final_rows),
        solve_seconds=report["solve_seconds"],
        mip_nodes=report["mip_nodes"],
        mip_gap=report["mip_gap"],
    )
