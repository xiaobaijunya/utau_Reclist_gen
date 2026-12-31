"""Route-cover planner for CVVC recording rows.

The default objective covers:
  * every plain/internal CV,
  * every "- C" consonant onset,
  * every V+C and V+V transition,
  * every "V R" ending (the end of each row is an implicit R/rest boundary).

Optional post-passes can also require every "- CV" start and/or every
non-pure CV_R ending.  The optional passes append rows with internal R
separators and never alter base rows or core rows.

By default every non-initial segment ending produces CVR (``CV_R``).  The
optional ``end_cvr_as_cv`` mode instead makes that ending a normal CV alias
and emits no CVR at all.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from typing import Iterable

from .coverage import Coverage, scan_coverage
from .exclusions import (
    build_exclusion_report,
    resolve_excluded_transitions,
)
from .presamp import PhonemeModel


@dataclass(frozen=True)
class GenerationConfig:
    length: int = 8
    cover_start_cv: bool = False
    cover_end_cv: bool = False
    restarts: int = 24
    seed: int = 20261226
    order: str = "random"
    end_cvr_as_cv: bool = False
    excluded_vc: tuple[str, ...] = ()

    def validate(self) -> None:
        if self.length < 3:
            raise ValueError("每行音素数 length 至少为 3。")
        if self.restarts < 1:
            raise ValueError("restarts 至少为 1。")
        if self.order not in {"random", "vowel", "consonant"}:
            raise ValueError("order 必须是 random、vowel 或 consonant。")
        if self.end_cvr_as_cv and self.cover_end_cv:
            raise ValueError(
                "“结尾CVR当普通CV”和“补齐结尾CVR”不能同时开启："
                "前者不生成 CVR，后者要求补齐 CVR。"
            )


@dataclass
class GenerationResult:
    rows: list[list[str]]
    base_row_count: int
    generated_row_count: int
    coverage: Coverage
    report: dict
    excluded_transitions: frozenset[tuple[str, str]] = frozenset()


def read_base_reclist(path, model: PhonemeModel) -> list[list[str]]:
    rows: list[list[str]] = []
    with open(path, "r", encoding="utf-8-sig") as handle:
        for line_number, raw in enumerate(handle, 1):
            line = raw.strip()
            if not line:
                continue
            phones = [item.strip() for item in line.split("_") if item.strip()]
            if not phones:
                continue
            if phones[0] == "R" or phones[-1] == "R":
                raise ValueError(
                    f"基础录音表第 {line_number} 行不能以 R 开头或结尾；R 只能放在行内。"
                )
            for phone in phones:
                if phone != "R" and phone not in model.token_vowel:
                    raise ValueError(f"基础录音表第 {line_number} 行含未知音素：{phone!r}")
            rows.append(phones)
    return rows


def _required_transitions(
    model: PhonemeModel,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
) -> set[tuple[str, str]]:
    return {
        (vowel, group)
        for vowel in model.vowels
        for group in model.classes
        if (vowel, group) not in excluded_transitions
    }


def _missing_components(
    model: PhonemeModel,
    coverage: Coverage,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
):
    plain = set(model.tokens) - coverage.plain_cv
    transitions = (
        _required_transitions(model, excluded_transitions) - coverage.transitions
    )
    start_c = [group for group in model.actual_groups if group not in coverage.start_c]
    start_pure = [token for token in model.pure_tokens if token not in coverage.start_cv]
    vr = set(model.vowels) - coverage.vr
    return plain, transitions, start_c, start_pure, vr


def _core_is_complete(
    model: PhonemeModel,
    coverage: Coverage,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
) -> bool:
    return (
        len(coverage.plain_cv) == len(model.tokens)
        and coverage.transitions
        >= _required_transitions(model, excluded_transitions)
        and set(model.actual_groups) <= coverage.start_c
        and set(model.pure_tokens) <= coverage.start_cv
        and set(model.vowels) <= coverage.vr
    )


def row_lower_bound_reference(
    model: PhonemeModel,
    config: GenerationConfig,
    excluded_transitions: frozenset[tuple[str, str]] | None = None,
) -> dict:
    """Return a counting lower bound for rows without base-table input.

    This is a rigorous lower bound, not a claim that it is attainable or the
    exact optimum.  Core-only rows have no explicit R and contribute one start
    and one VR each.  Optional boundary rows may contain R segments, allowing
    several starts or endings per row; those configurations use segment-based
    capacities instead.  Base rows can be arbitrarily long, so no reference is
    returned for them by the caller.
    """

    config.validate()
    if excluded_transitions is None:
        excluded_transitions = resolve_excluded_transitions(
            model, config.excluded_vc
        )
    length = config.length
    pure = set(model.pure_tokens)
    actual_groups = set(model.actual_groups)
    optional_boundaries = config.cover_start_cv or config.cover_end_cv
    plain_capacity = length - 1 if config.end_cvr_as_cv else length - 2
    if optional_boundaries:
        segments_per_row = (length + 1) // 2
        ending_segments_per_row = (length + 1) // 3
        requirements = {
            "plain_cv": (len(model.tokens), plain_capacity),
            "transitions": (len(model.vowels) * len(model.classes), length - 1),
            "core_actual_starts": (len(actual_groups), 1),
            "core_pure_starts": (len(pure), segments_per_row),
            "vr": (len(model.vowels), segments_per_row),
        }
        if config.cover_start_cv:
            requirements["optional_start_cv"] = (
                len(model.tokens),
                segments_per_row,
            )
        if config.cover_end_cv:
            requirements["optional_end_cv"] = (
                len(model.tokens) - len(pure),
                ending_segments_per_row,
            )
        scope = "core_with_optional_boundaries"
    else:
        # A pure-token start can also satisfy the actual start group of that
        # token (the shared VV fallback group in --no-vv mode).  Every
        # remaining start group needs its own core-row start.
        groups_covered_by_pure = {
            model.onset_of[token] for token in pure
        } & actual_groups
        start_requirements = len(pure) + len(actual_groups - groups_covered_by_pure)
        requirements = {
            "plain_cv": (len(model.tokens), plain_capacity),
            "transitions": (len(model.vowels) * len(model.classes), length - 1),
            "starts": (start_requirements, 1),
            "vr": (len(model.vowels), 1),
        }
        scope = "core_only"
    constraints = {}
    for name, (required, capacity) in requirements.items():
        constraints[name] = {
            "required": required,
            "capacity_per_row": capacity,
            "row_lower_bound": (required + capacity - 1) // capacity,
        }
    required_transitions = len(_required_transitions(model, excluded_transitions))
    transition_constraint = constraints["transitions"]
    transition_constraint["required"] = required_transitions
    transition_constraint["row_lower_bound"] = (
        required_transitions + transition_constraint["capacity_per_row"] - 1
    ) // transition_constraint["capacity_per_row"]
    return {
        "rows_lower_bound": max(
            item["row_lower_bound"] for item in constraints.values()
        ),
        "is_exact_optimum": False,
        "scope": scope,
        "allows_explicit_r": optional_boundaries,
        "excluded_transition_pair_count": len(excluded_transitions),
        "constraints": constraints,
    }


def ordered_tokens_for(model: PhonemeModel, order: str) -> list[str]:
    """Return the deterministic prefix-token order for an ordered mode."""
    if order == "vowel":
        return list(model.tokens)
    if order == "consonant":
        result: list[str] = []
        seen: set[str] = set()
        # Use the flattened encounter order of the original [CONSONANT] rows.
        # Merging duplicate group rows must not move their later CVs ahead of
        # tokens from other groups that appeared between the duplicates.
        for token in model.consonant_cv_tokens:
            if token in model.token_vowel and token not in seen:
                seen.add(token)
                result.append(token)
        return result
    return []


def _ordered_prefix_rows(
    model: PhonemeModel,
    config: GenerationConfig,
    initial: Coverage,
) -> list[list[str]]:
    """Lay out not-yet-covered plain CV tokens in section order.

    The first token of the section is the first token of the first new row.
    Full rows follow before any random supplement rows.  A partial final row
    is padded to ``length`` with earlier tokens so every row keeps the standard
    2L-1 utilization capacity.
    """

    ordered = ordered_tokens_for(model, config.order)
    if not ordered:
        return []
    pending = [token for token in ordered if token not in initial.plain_cv]
    rows: list[list[str]] = []
    for start in range(0, len(pending), config.length):
        row = list(pending[start:start + config.length])
        if len(row) < config.length:
            fillers = [token for token in ordered if token not in row] or ordered
            index = 0
            while len(row) < config.length:
                row.append(fillers[index % len(fillers)])
                index += 1
        rows.append(row)
    return rows


def _greedy_attempt(
    model: PhonemeModel,
    config: GenerationConfig,
    initial: Coverage,
    seed: int,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[list[list[str]], bool, int]:
    """Build new rows from an existing coverage state.

    Every default row is a path of (length-1) transition edges using normal
    tokens only.  The boundary after the last token is an implicit R/rest, so
    the last token's vowel supplies the "V R" alias without writing "_R".
    The planner spends new edge labels first, fills internal plain CV slots at
    the same time, and chooses the final vowel to cover missing VR aliases.
    """

    length = config.length
    rng = random.Random(seed)
    token_vowel = model.token_vowel
    onset_of = model.onset_of
    tokens = list(model.tokens)
    tokens_by_vowel = {v: [t for t in tokens if token_vowel[t] == v] for v in model.vowels}

    remaining_edges = (
        _required_transitions(model, excluded_transitions) - initial.transitions
    )
    # Insert vowels in presamp order up front.  Later tie-breaking uses this
    # order, so keeping it independent of set/hash iteration makes the seed
    # reproducible across Python processes.
    rem_by_vowel = Counter({vowel: 0 for vowel in model.vowels})
    for vowel, _group in remaining_edges:
        rem_by_vowel[vowel] += 1
    plain_covered = set(initial.plain_cv)
    missing_c = [g for g in model.actual_groups if g not in initial.start_c]
    missing_pure = [t for t in model.pure_tokens if t not in initial.start_cv]
    missing_vr = set(model.vowels) - initial.vr
    final_counts_as_plain = config.end_cvr_as_cv
    rows: list[list[str]] = []

    def missing_count() -> int:
        return (
            len(remaining_edges)
            + len(model.tokens)
            - len(plain_covered)
            + len(missing_c)
            + len(missing_pure)
            + len(missing_vr)
        )

    def choose(y_candidates, score_fn):
        best_score = float("-inf")
        best = []
        for token in y_candidates:
            score = score_fn(token) + rng.random() * 1e-4
            if score > best_score + 1e-12:
                best_score = score
                best = [token]
            elif abs(score - best_score) <= 1e-12:
                best.append(token)
        return rng.choice(best)

    def take_edge(vowel: str, token: str) -> None:
        key = (vowel, onset_of[token])
        if key in remaining_edges:
            remaining_edges.remove(key)
            rem_by_vowel[vowel] -= 1

    edge_weight = 100.0
    plain_weight = 1.0
    state_weight = 0.02
    row_limit = max(500, 4 * len(model.tokens))

    while missing_count() and len(rows) < row_limit:
        missing_c_set = set(missing_c)
        missing_pure_set = set(missing_pure)
        needed_starts = list(missing_pure)
        for group in missing_c:
            for token in model.groups[group]:
                if token not in needed_starts:
                    needed_starts.append(token)
        if needed_starts:
            # One row start can cover both a mandatory pure-vowel -V alias and
            # a missing consonant (or fallback VV-group) onset.
            start = max(
                needed_starts,
                key=lambda token: (
                    int(token in missing_pure_set)
                    + int(onset_of[token] in missing_c_set),
                    rem_by_vowel[token_vowel[token]],
                    rng.random(),
                ),
            )
        else:
            best_remaining = max(rem_by_vowel.values())
            vowel_choices = [v for v, count in rem_by_vowel.items() if count == best_remaining]
            start_vowel = rng.choice(vowel_choices)
            start = rng.choice(tokens_by_vowel[start_vowel])
        row = [start]
        current_vowel = token_vowel[start]
        if start in missing_pure:
            missing_pure.remove(start)
        if onset_of[start] in missing_c:
            missing_c.remove(onset_of[start])

        for position in range(1, length):
            internal = position <= length - 2
            final = position == length - 1
            counts_as_plain = internal or (final and final_counts_as_plain)
            target = choose(
                tokens,
                lambda token: (
                    edge_weight * ((current_vowel, onset_of[token]) in remaining_edges)
                    + plain_weight * (counts_as_plain and token not in plain_covered)
                    + state_weight * rem_by_vowel[token_vowel[token]]
                    + (1e7 if final and token_vowel[token] in missing_vr else 0)
                ),
            )
            row.append(target)
            take_edge(current_vowel, target)
            if counts_as_plain:
                plain_covered.add(target)
            current_vowel = token_vowel[target]
            if final:
                # The end of the row is an implicit R boundary.
                missing_vr.discard(current_vowel)
        rows.append(row)

    return rows, missing_count() == 0, missing_count()


def _pad_normal(row: list[str], length: int, filler: str) -> list[str]:
    while len(row) < length:
        row.append(filler)
    return row[:length]


def _complete_core_fallback(
    model: PhonemeModel,
    rows: list[list[str]],
    length: int,
    end_cvr_as_cv: bool = False,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
) -> None:
    """Guaranteed, intentionally simple completion used only if heuristics fail."""

    filler = model.tokens[0]
    while True:
        coverage = scan_coverage(
            rows,
            model,
            end_cvr_as_cv=end_cvr_as_cv,
            excluded_transitions=excluded_transitions,
        )
        plain, transitions, start_c, start_pure, vr = _missing_components(
            model, coverage, excluded_transitions
        )
        if not (plain or transitions or start_c or start_pure or vr):
            return
        if transitions:
            vowel, group = sorted(transitions)[0]
            left = next(t for t in model.tokens if model.token_vowel[t] == vowel)
            right = model.groups[group][0]
            row = _pad_normal([left, right], length, filler)
        elif plain:
            token = sorted(plain)[0]
            row = _pad_normal([filler, token], length, filler)
        elif start_c:
            group = start_c[0]
            row = _pad_normal([model.groups[group][0]], length, filler)
        elif start_pure:
            row = _pad_normal([start_pure[0]], length, filler)
        else:
            vowel = sorted(vr)[0]
            right = next(t for t in model.tokens if model.token_vowel[t] == vowel)
            # Last token supplies "V R" against the implicit end boundary.
            row = [filler] * (length - 1) + [right]
        rows.append(row)


def _append_boundary_rows(
    model: PhonemeModel,
    rows: list[list[str]],
    length: int,
    cover_start: bool,
    cover_end: bool,
    end_cvr_as_cv: bool = False,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
) -> None:
    if not (cover_start or cover_end):
        return
    end_targets = [t for t in model.tokens if t not in set(model.pure_tokens)]
    while True:
        coverage = scan_coverage(
            rows,
            model,
            end_cvr_as_cv=end_cvr_as_cv,
            excluded_transitions=excluded_transitions,
        )
        missing_start = (
            [t for t in model.tokens if t not in coverage.start_cv] if cover_start else []
        )
        missing_end = [t for t in end_targets if t not in coverage.end_cv] if cover_end else []
        if not missing_start and not missing_end:
            return

        if missing_end:
            # A token after R is a "-CV" start and is not counted as "CV_R".
            # An ending therefore needs a two-token segment [lead, end].
            # Pair it with a missing start when possible; otherwise the ending
            # token itself is the least wasteful structural lead-in.
            starts = list(missing_start)
            ends = missing_end[: (length + 1) // 3]
            row: list[str] = []
            for end_token in ends:
                start_token = starts.pop(0) if starts else end_token
                if row:
                    row.append("R")
                row.extend((start_token, end_token))
            # Pack any remaining missing starts as one-token segments into the
            # unused capacity rather than padding with an unrelated token.
            while starts and len(row) + 2 <= length:
                row.extend(("R", starts.pop(0)))
            rows.append(row)
            continue

        # Only "-CV" starts remain.  One token per segment is sufficient;
        # do not pad the final, shorter row with arbitrary filler syllables.
        chunk = missing_start[: (length + 1) // 2]
        row = []
        for token in chunk:
            if row:
                row.append("R")
            row.append(token)
        rows.append(row)


def generate_reclist(
    model: PhonemeModel,
    config: GenerationConfig | None = None,
    base_rows: Iterable[Iterable[str]] | None = None,
) -> GenerationResult:
    config = config or GenerationConfig()
    config.validate()
    end_cvr_as_cv = config.end_cvr_as_cv
    excluded_transitions = resolve_excluded_transitions(model, config.excluded_vc)
    base = [list(row) for row in (base_rows or [])]
    for index, row in enumerate(base, 1):
        if not row or row[0] == "R" or row[-1] == "R":
            raise ValueError(f"基础行第 {index} 行不能为空，也不能以 R 开头或结尾。")
    # Validate and count base rows even when the solver adds no rows.
    base_coverage = scan_coverage(
        base,
        model,
        end_cvr_as_cv=end_cvr_as_cv,
        excluded_transitions=excluded_transitions,
    )
    base_row_count = len(base)
    rows = list(base)

    if not _core_is_complete(model, base_coverage, excluded_transitions):
        prefix_rows = _ordered_prefix_rows(model, config, base_coverage)
        prefix_coverage = scan_coverage(
            base + prefix_rows,
            model,
            end_cvr_as_cv=end_cvr_as_cv,
            excluded_transitions=excluded_transitions,
        )
        best_rows: list[list[str]] | None = None
        for attempt in range(config.restarts):
            extra, complete, _missing = _greedy_attempt(
                model,
                config,
                prefix_coverage,
                config.seed + attempt * 1_000_003,
                excluded_transitions,
            )
            candidate = prefix_rows + extra
            if complete and (best_rows is None or len(candidate) < len(best_rows)):
                best_rows = candidate
        if best_rows is None:
            rows.extend(prefix_rows)
            _complete_core_fallback(
                model,
                rows,
                config.length,
                end_cvr_as_cv=end_cvr_as_cv,
                excluded_transitions=excluded_transitions,
            )
        else:
            rows.extend(best_rows)
        # Safety net: verifies the actual UTAU alias rules rather than only
        # trusting the planner's incremental counters.
        if not _core_is_complete(
            model,
            scan_coverage(
                rows,
                model,
                end_cvr_as_cv=end_cvr_as_cv,
                excluded_transitions=excluded_transitions,
            ),
            excluded_transitions,
        ):
            _complete_core_fallback(
                model,
                rows,
                config.length,
                end_cvr_as_cv=end_cvr_as_cv,
                excluded_transitions=excluded_transitions,
            )
    else:
        # Base rows already cover core; only optional boundary passes may run.
        rows = list(base)

    core_row_count = len(rows)
    _append_boundary_rows(
        model,
        rows,
        config.length,
        config.cover_start_cv,
        config.cover_end_cv,
        end_cvr_as_cv=end_cvr_as_cv,
        excluded_transitions=excluded_transitions,
    )
    coverage = scan_coverage(
        rows,
        model,
        end_cvr_as_cv=end_cvr_as_cv,
        excluded_transitions=excluded_transitions,
    )
    if not _core_is_complete(model, coverage, excluded_transitions):
        raise AssertionError("内部错误：最终核心覆盖仍未满足，请保留输入文件并反馈。")
    if config.cover_start_cv and not (set(model.tokens) <= coverage.start_cv):
        raise AssertionError("内部错误：-CV 完整覆盖未满足。")
    if config.cover_end_cv:
        targets = set(model.tokens) - set(model.pure_tokens)
        if not (targets <= coverage.end_cv):
            raise AssertionError("内部错误：CV_R 完整覆盖未满足。")
    if end_cvr_as_cv and coverage.end_cv:
        raise AssertionError("内部错误：结尾 CVR 当 CV 时不应再生成 CV_R。")

    mathematical_reference = (
        row_lower_bound_reference(model, config, excluded_transitions)
        if base_row_count == 0
        else None
    )
    report = {
        "length": config.length,
        "cover_start_cv": config.cover_start_cv,
        "cover_end_cv": config.cover_end_cv,
        "end_cvr_as_cv": end_cvr_as_cv,
        "restarts": config.restarts,
        "seed": config.seed,
        "order": config.order,
        "vv_mode": "pairwise" if model.generate_vv else "fallback_group",
        "vv_tokens": list(model.pure_tokens),
        "pure_start_required": list(model.pure_tokens),
        "vv_fallback_group_added": model.vv_fallback_added,
        "total_rows": len(rows),
        "base_rows": base_row_count,
        "generated_rows": len(rows) - base_row_count,
        "core_rows_including_base": core_row_count,
        "optional_boundary_rows": len(rows) - core_row_count,
        "mathematical_reference": mathematical_reference,
        "tokens": len(model.tokens),
        "vowels": len(model.vowels),
        "classes": len(model.classes),
        "actual_consonants": len(model.actual_groups),
        "transition_classes": list(model.classes),
        "excluded_vc": build_exclusion_report(
            model, config.excluded_vc, excluded_transitions, rows
        ),
        "coverage": {
            "start_cv": len(coverage.start_cv),
            "plain_cv": len(coverage.plain_cv),
            "end_cv": len(coverage.end_cv),
            "start_c": len(coverage.start_c),
            "transitions_vc_vv": len(coverage.transitions),
            "vr": len(coverage.vr),
            "pure_starts": sum(
                1 for token in model.pure_tokens if token in coverage.start_cv
            ),
        },
        "required": {
            "plain_cv": len(model.tokens),
            "start_c": len(model.actual_groups),
            "pure_starts": len(model.pure_tokens),
            "transitions_vc_vv": len(
                _required_transitions(model, excluded_transitions)
            ),
            "transitions_before_exclusion": len(model.vowels) * len(model.classes),
            "vr": len(model.vowels),
            "start_cv_total": len(model.tokens) if config.cover_start_cv else len(model.pure_tokens),
            "optional_start_cv": (
                len(model.tokens) - len(model.pure_tokens)
                if config.cover_start_cv
                else 0
            ),
            "optional_end_cv": len(
                set(model.tokens) - set(model.pure_tokens)
            )
            if config.cover_end_cv
            else 0,
        },
    }
    return GenerationResult(
        rows=rows,
        base_row_count=base_row_count,
        generated_row_count=len(rows) - base_row_count,
        coverage=coverage,
        report=report,
        excluded_transitions=excluded_transitions,
    )
