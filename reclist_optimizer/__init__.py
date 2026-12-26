"""CVVC reclist generator with an explicit coverage model and route planner."""

from .presamp import PhonemeModel, PresampError, load_presamp, parse_presamp
from .solver import (
    GenerationConfig,
    GenerationResult,
    generate_reclist,
    row_lower_bound_reference,
)
from .coverage import Coverage, scan_coverage, build_oto_entries
from .pipeline import OutputBundle, compute_utilization, write_generation_outputs

__all__ = [
    "PhonemeModel",
    "PresampError",
    "load_presamp",
    "parse_presamp",
    "GenerationConfig",
    "GenerationResult",
    "generate_reclist",
    "row_lower_bound_reference",
    "Coverage",
    "scan_coverage",
    "build_oto_entries",
    "OutputBundle",
    "compute_utilization",
    "write_generation_outputs",
]
