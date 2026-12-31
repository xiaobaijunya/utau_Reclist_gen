"""Shared artifact writer and utilization calculation for the generation chain."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .coverage import build_oto_entries
from .presamp import PhonemeModel
from .solver import GenerationResult


@dataclass
class OutputBundle:
    output_dir: Path
    reclist_path: Path
    oto_path: Path
    report_path: Path
    effective_presamp_path: Path
    entries: list[tuple[str, str, str]]
    report: dict


def compute_utilization(
    model: PhonemeModel,
    result: GenerationResult,
    entries: list[tuple[str, str, str]],
) -> dict | None:
    """Calculate utilization for pure-normal core rows.

    For a row of L normal tokens, ignoring -C and V R, the row can generate:
      * L CV-side aliases: one -CV, L-2 plain CV, one CV_R;
      * L-1 VC/VV transitions.
    Capacity per row is therefore 2L-1.  Actual useful aliases are all unique
    oto entries minus unique -C aliases and unique V R aliases.
    """

    rows = result.rows
    if any("R" in row for row in rows):
        return None
    if any(not row for row in rows):
        return None
    length = result.report["length"]
    if any(len(row) != length for row in rows):
        return None
    actual_groups = set(model.actual_groups)
    vowels = set(model.vowels)
    start_c = sum(
        1 for _filename, alias, _values in entries
        if alias.startswith("- ") and alias[2:] in actual_groups
    )
    vr = sum(
        1 for _filename, alias, _values in entries
        if alias.endswith(" R") and alias[:-2] in vowels
    )
    oto_total = len(entries)
    useful = oto_total - start_c - vr
    capacity_per_row = 2 * length - 1
    theoretical_capacity = len(rows) * capacity_per_row
    utilization = useful / theoretical_capacity if theoretical_capacity else 0.0
    return {
        "rows": len(rows),
        "length": length,
        "capacity_per_row": capacity_per_row,
        "theoretical_capacity": theoretical_capacity,
        "oto_total": oto_total,
        "start_c_aliases": start_c,
        "vr_aliases": vr,
        "useful_aliases": useful,
        "utilization": utilization,
        "utilization_percent": round(utilization * 100, 2),
    }


def write_generation_outputs(
    model: PhonemeModel,
    result: GenerationResult,
    output_dir: str | Path,
    presamp_source: str | Path,
    base_source: str | Path | None = None,
) -> OutputBundle:
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    reclist_path = out / "Reclist.txt"
    oto_path = out / "oto.ini"
    report_path = out / "report.json"
    effective_presamp_path = out / "presamp_effective.ini"

    with effective_presamp_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(model.effective_text)
    with reclist_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in result.rows:
            handle.write("_" + "_".join(row) + "\n")

    end_cvr_as_cv = bool(result.report.get("end_cvr_as_cv", False))
    entries = build_oto_entries(
        result.rows,
        model,
        end_cvr_as_cv=end_cvr_as_cv,
        excluded_transitions=result.excluded_transitions,
    )
    with oto_path.open("w", encoding="utf-8", newline="\n") as handle:
        for filename, alias, values in entries:
            handle.write(f"{filename}={alias},{values}\n")

    report = dict(result.report)
    report["oto_entries"] = len(entries)
    report["presamp"] = str(Path(presamp_source).resolve())
    report["base"] = str(Path(base_source).resolve()) if base_source is not None else None
    report["presamp_effective"] = str(effective_presamp_path)
    report["utilization"] = compute_utilization(model, result, entries)
    with report_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    return OutputBundle(
        output_dir=out,
        reclist_path=reclist_path,
        oto_path=oto_path,
        report_path=report_path,
        effective_presamp_path=effective_presamp_path,
        entries=entries,
        report=report,
    )
