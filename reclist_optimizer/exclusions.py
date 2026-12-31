"""VC/VV transition exclusions shared by both generation paths."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    from .presamp import PhonemeModel


_RULE_SEPARATORS = re.compile(r"[,，;；]+")
_NAMED_RULE = re.compile(r"^([vVcC])\s*:\s*(\S+)$")
_PAIR_RULE = re.compile(r"^(\S+?)(?:\s*=\s*|\s+)(\S+)$")


class TransitionExclusionError(ValueError):
    """Invalid or unresolvable VC/VV exclusion rule."""


def split_exclusion_rules(values: str | Iterable[str] | None) -> tuple[str, ...]:
    """Split config/CLI values into individual rules.

    Commas, Chinese commas and semicolons separate rules.  Whitespace or ``=``
    inside one rule separates the V and C sides of an exact pair, so spaces
    must not be used as rule separators.
    """

    if values is None:
        return ()
    if isinstance(values, str):
        values = (values,)
    rules: list[str] = []
    for value in values:
        for part in _RULE_SEPARATORS.split(str(value)):
            rule = part.strip()
            if rule:
                rules.append(rule)
    return tuple(rules)


def parse_exclusion_rule(rule: str) -> tuple[str, str, str]:
    """Return ``("v", name, "")``, ``("c", name, "")`` or ``("pair", v, c)``."""

    text = rule.strip()
    if not text:
        raise TransitionExclusionError("排除VC/VV 的规则不能为空。")
    named = _NAMED_RULE.fullmatch(text)
    if named:
        return named.group(1).lower(), named.group(2), ""
    pair = _PAIR_RULE.fullmatch(text)
    if pair:
        return "pair", pair.group(1), pair.group(2)
    raise TransitionExclusionError(
        f"无法解析排除规则 {rule!r}；请写成 V:元音名、C:辅音组名或「元音名 辅音组名」。"
    )


def resolve_excluded_transitions(
    model: "PhonemeModel",
    values: str | Iterable[str] | None,
) -> frozenset[tuple[str, str]]:
    """Expand exclusion rules to the concrete (V, C-class) pairs they prohibit."""

    excluded: set[tuple[str, str]] = set()
    vowels = set(model.vowels)
    classes = set(model.classes)
    for rule in split_exclusion_rules(values):
        kind, left, right = parse_exclusion_rule(rule)
        if kind == "v":
            if left not in vowels:
                raise TransitionExclusionError(
                    f"排除规则 {rule!r} 中的 V 名 {left!r} 不存在；"
                    f"可用的 V 名来自 presamp 的 [VOWEL] 首字段。"
                )
            excluded.update((left, cls) for cls in model.classes)
        elif kind == "c":
            if left not in classes:
                raise TransitionExclusionError(
                    f"排除规则 {rule!r} 中的 C 组名 {left!r} 不存在；"
                    f"可用的 C 组名包括真实辅音组"
                    + ("和 VV 兜底组。" if "VV" in classes else "以及逐对 VV 模式下的纯元音类别。")
                )
            excluded.update((vowel, left) for vowel in model.vowels)
        else:
            if left not in vowels:
                raise TransitionExclusionError(
                    f"排除规则 {rule!r} 中的 V 名 {left!r} 不存在。"
                )
            if right not in classes:
                raise TransitionExclusionError(
                    f"排除规则 {rule!r} 中的 C 组名 {right!r} 不存在。"
                )
            excluded.add((left, right))
    return frozenset(excluded)


def ordered_excluded_pairs(
    model: "PhonemeModel",
    excluded: Iterable[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    """Return excluded pairs in presamp order for stable reports."""

    excluded_set = set(excluded)
    return tuple(
        (vowel, cls)
        for vowel in model.vowels
        for cls in model.classes
        if (vowel, cls) in excluded_set
    )


def present_transition_pairs(
    rows: Iterable[Iterable[str]],
    model: "PhonemeModel",
) -> set[tuple[str, str]]:
    """Return all VC/VV pairs physically adjacent in recording rows."""

    present: set[tuple[str, str]] = set()
    for row in rows:
        phones = list(row)
        for left, right in zip(phones, phones[1:]):
            if left != "R" and right != "R":
                present.add((model.token_vowel[left], model.onset_of[right]))
    return present


def build_exclusion_report(
    model: "PhonemeModel",
    rules: Iterable[str],
    excluded: frozenset[tuple[str, str]],
    rows: Iterable[Iterable[str]],
) -> dict:
    """Describe what was excluded and what remains only as a row by-product."""

    pairs = ordered_excluded_pairs(model, excluded)
    incidental = present_transition_pairs(rows, model) & set(excluded)
    ordered_incidental = ordered_excluded_pairs(model, incidental)
    return {
        "rules": list(split_exclusion_rules(rules)),
        "pairs": [list(pair) for pair in pairs],
        "pair_count": len(pairs),
        "incidental_pairs": [list(pair) for pair in ordered_incidental],
        "incidental_pair_count": len(ordered_incidental),
    }
