"""Parse presamp.ini and build an effective CVVC phoneme model.

VV tokens are defined as VOWEL tokens absent from every real CONSONANT group.
The special group name "VV" is a fallback connector, not a real consonant:
  * --no-vv (default): pure vowels share the "VV" target group, producing one
    V VV fallback transition per vowel plus the required -V starts.
  * --vv: each pure vowel is its own transition target, producing pairwise
    VV aliases such as "a ai".
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple


FALLBACK_VV_NAME = "VV"


class PresampError(ValueError):
    """Raised when a presamp file cannot be interpreted safely."""


@dataclass(frozen=True)
class PhonemeModel:
    vowels: Tuple[str, ...]
    vowel_tokens: Dict[str, Tuple[str, ...]]
    consonants: Tuple[str, ...]
    consonant_tokens: Dict[str, Tuple[str, ...]]
    tokens: Tuple[str, ...]
    token_vowel: Dict[str, str]
    consonant_cv_tokens: Tuple[str, ...]
    pure_tokens: Tuple[str, ...]
    onset_of: Dict[str, str]
    groups: Dict[str, Tuple[str, ...]]
    classes: Tuple[str, ...]
    actual_groups: Tuple[str, ...]
    generate_vv: bool
    vv_fallback_added: bool
    effective_text: str

    def tokens_by_vowel(self) -> Dict[str, Tuple[str, ...]]:
        return {
            vowel: tuple(t for t in self.tokens if self.token_vowel[t] == vowel)
            for vowel in self.vowels
        }

    def tokens_by_group(self) -> Dict[str, Tuple[str, ...]]:
        return {name: self.groups[name] for name in self.classes}


def _read_sections(text: str) -> Dict[str, list[str]]:
    sections: Dict[str, list[str]] = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip().upper()
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    return sections


def _effective_presamp_text(text: str, vv_tokens: Tuple[str, ...]) -> str:
    """Return a copy with the fallback VV line inserted/replaced or removed.

    Existing input files are never modified.  For --vv, the special VV
    CONSONANT group is removed from the effective copy so presamp uses the
    pairwise VV aliases we generate.  For --no-vv, it is inserted/replaced
    with the discovered pure-vowel tokens.
    """

    lines = text.splitlines()
    consonant_header = None
    for index, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if stripped[1:-1].strip().upper() == "CONSONANT":
                consonant_header = index
                break

    in_consonant = False
    filtered: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_consonant = stripped[1:-1].strip().upper() == "CONSONANT"
            filtered.append(raw)
            continue
        if in_consonant and stripped and not stripped.startswith((";", "#")) and "=" in stripped:
            key = stripped.split("=", 1)[0].strip().upper()
            if key == FALLBACK_VV_NAME:
                continue
        filtered.append(raw)

    if vv_tokens:
        fallback_line = f"{FALLBACK_VV_NAME}=" + ",".join(vv_tokens) + "=0"
        header = next(
            (
                i for i, raw in enumerate(filtered)
                if raw.strip().startswith("[")
                and raw.strip().endswith("]")
                and raw.strip()[1:-1].strip().upper() == "CONSONANT"
            ),
            None,
        )
        if header is None:
            if filtered and filtered[-1].strip():
                filtered.append("")
            filtered.extend(["[CONSONANT]", fallback_line])
        else:
            filtered.insert(header + 1, fallback_line)
    return "\n".join(filtered).rstrip("\n") + "\n"


def parse_presamp(text: str, *, generate_vv: bool = False) -> PhonemeModel:
    sections = _read_sections(text)
    if "VOWEL" not in sections or not sections["VOWEL"]:
        raise PresampError("presamp.ini 缺少非空的 [VOWEL] 段。")

    vowel_cv: Dict[str, Tuple[str, ...]] = {}
    vowels: list[str] = []
    tokens: list[str] = []
    token_vowel: Dict[str, str] = {}
    for line in sections["VOWEL"]:
        parts = line.split("=")
        if len(parts) < 3:
            raise PresampError(f"[VOWEL] 行格式不正确（应为 元音=元音=CV列表...）：{line}")
        vowel = parts[0].strip()
        cv_list = tuple(item.strip() for item in parts[2].split(",") if item.strip())
        if not vowel or not cv_list:
            raise PresampError(f"[VOWEL] 行缺少元音或 CV 列表：{line}")
        if vowel not in vowel_cv:
            vowels.append(vowel)
            vowel_cv[vowel] = cv_list
        for token in cv_list:
            if token not in token_vowel:
                tokens.append(token)
            token_vowel[token] = vowel

    raw_consonant_cv: Dict[str, Tuple[str, ...]] = {}
    raw_consonants: list[str] = []
    real_consonant_tokens: list[str] = []
    real_onset_of: Dict[str, str] = {}
    for line in sections.get("CONSONANT", []):
        parts = line.split("=")
        if len(parts) < 2:
            raise PresampError(f"[CONSONANT] 行格式不正确（应为 辅音组=CV列表...）：{line}")
        name = parts[0].strip()
        cv_list = tuple(item.strip() for item in parts[1].split(",") if item.strip())
        if not name or not cv_list:
            raise PresampError(f"[CONSONANT] 行缺少辅音组名或 CV 列表：{line}")
        if name not in raw_consonant_cv:
            raw_consonants.append(name)
            raw_consonant_cv[name] = cv_list
        if name.upper() == FALLBACK_VV_NAME:
            continue
        for token in cv_list:
            if token not in real_consonant_tokens:
                real_consonant_tokens.append(token)
            real_onset_of[token] = name

    real_set = set(real_consonant_tokens)
    pure = tuple(token for token in tokens if token not in real_set)
    pure_set = set(pure)

    effective_onset: Dict[str, str] = {}
    for token in tokens:
        if token in pure_set:
            effective_onset[token] = token if generate_vv else FALLBACK_VV_NAME
        else:
            effective_onset[token] = real_onset_of[token]

    groups: Dict[str, list[str]] = {}
    for token in tokens:
        groups.setdefault(effective_onset[token], []).append(token)
    real_groups = [
        name for name in raw_consonants
        if name.upper() != FALLBACK_VV_NAME and name in groups and groups[name]
    ]
    if generate_vv:
        class_order = list(real_groups)
        class_order.extend(token for token in pure if token in groups)
        actual_groups = tuple(real_groups)
    else:
        class_order = list(real_groups)
        if pure:
            class_order.append(FALLBACK_VV_NAME)
        actual_groups = tuple(real_groups) + ((FALLBACK_VV_NAME,) if pure else ())

    missing_vowels = [v for v in vowels if not any(token_vowel[t] == v for t in tokens)]
    if missing_vowels:
        raise PresampError(f"这些元音没有对应 CV，无法生成其过渡与 VR：{', '.join(missing_vowels)}")
    if not actual_groups:
        raise PresampError("[CONSONANT] 段没有可用的辅音组。")

    effective_text = _effective_presamp_text(
        text,
        pure if not generate_vv else (),
    )
    return PhonemeModel(
        vowels=tuple(vowels),
        vowel_tokens=vowel_cv,
        consonants=tuple(name for name in raw_consonants if name.upper() != FALLBACK_VV_NAME),
        consonant_tokens=dict(raw_consonant_cv),
        tokens=tuple(tokens),
        token_vowel=token_vowel,
        consonant_cv_tokens=tuple(real_consonant_tokens),
        pure_tokens=pure,
        onset_of=effective_onset,
        groups={name: tuple(values) for name, values in groups.items()},
        classes=tuple(class_order),
        actual_groups=actual_groups,
        generate_vv=generate_vv,
        vv_fallback_added=bool(pure) and not generate_vv,
        effective_text=effective_text,
    )


def load_presamp(path: str | Path, *, generate_vv: bool = False) -> PhonemeModel:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise PresampError(f"无法读取 presamp 文件：{path}：{exc}") from exc
    return parse_presamp(text, generate_vv=generate_vv)
