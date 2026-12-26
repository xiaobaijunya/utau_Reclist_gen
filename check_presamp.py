#!/usr/bin/env python3
"""检查 presamp.ini 的 [VOWEL] / [CONSONANT] 读取、单边音素和重复项。"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path


TARGET_SECTIONS = ("VOWEL", "CONSONANT")


@dataclass(frozen=True)
class Occurrence:
    line: int
    row_key: str
    position: int


@dataclass
class SectionResult:
    name: str
    found: bool = False
    header_count: int = 0
    content_lines: int = 0
    parsed_lines: int = 0
    occurrences: list[tuple[str, Occurrence]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    @property
    def tokens(self) -> list[str]:
        return [token for token, _where in self.occurrences]

    @property
    def unique_tokens(self) -> set[str]:
        return {token for token, _where in self.occurrences}

    @property
    def duplicates(self) -> dict[str, list[Occurrence]]:
        groups: dict[str, list[Occurrence]] = {}
        for token, where in self.occurrences:
            groups.setdefault(token, []).append(where)
        return {token: places for token, places in groups.items() if len(places) > 1}


@dataclass
class CheckResult:
    vowel: SectionResult
    consonant: SectionResult

    @property
    def only_vowel(self) -> list[str]:
        return _ordered_unique(
            token for token, _where in self.vowel.occurrences
            if token not in self.consonant.unique_tokens
        )

    @property
    def only_consonant(self) -> list[str]:
        return _ordered_unique(
            token for token, _where in self.consonant.occurrences
            if token not in self.vowel.unique_tokens
        )

    @property
    def readable(self) -> bool:
        return (
            self.vowel.found
            and self.consonant.found
            and bool(self.vowel.occurrences)
            and bool(self.consonant.occurrences)
            and not self.vowel.issues
            and not self.consonant.issues
        )


def _ordered_unique(items) -> list[str]:
    return list(dict.fromkeys(items))


def _split_tokens(raw: str) -> tuple[list[str], bool]:
    """Return (non-empty tokens, had_empty_item)."""
    pieces = raw.split(",")
    tokens = [piece.strip() for piece in pieces if piece.strip()]
    return tokens, any(not piece.strip() for piece in pieces)


def analyze_presamp(text: str) -> CheckResult:
    sections = {
        name: SectionResult(name=name) for name in TARGET_SECTIONS
    }
    current: str | None = None
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            header = line[1:-1].strip().upper()
            current = header if header in sections else None
            if current is not None:
                section = sections[current]
                section.found = True
                section.header_count += 1
            continue
        if current is None:
            continue
        section = sections[current]
        section.content_lines += 1
        parts = [part.strip() for part in line.split("=")]
        if current == "VOWEL":
            if len(parts) < 3 or not parts[0] or not parts[2]:
                section.issues.append(
                    f"第 {line_number} 行格式错误（VOWEL 应为 名称=名称=CV列表...）：{line}"
                )
                continue
            row_key = parts[0]
            raw_tokens = parts[2]
        else:
            if len(parts) < 2 or not parts[0] or not parts[1]:
                section.issues.append(
                    f"第 {line_number} 行格式错误（CONSONANT 应为 名称=CV列表...）：{line}"
                )
                continue
            row_key = parts[0]
            raw_tokens = parts[1]

        tokens, had_empty = _split_tokens(raw_tokens)
        if not tokens:
            section.issues.append(f"第 {line_number} 行没有可读取的音素：{line}")
            continue
        if had_empty:
            section.issues.append(f"第 {line_number} 行的音素列表含空项目（已忽略空项）：{line}")
        section.parsed_lines += 1
        for position, token in enumerate(tokens, 1):
            section.occurrences.append(
                (token, Occurrence(line=line_number, row_key=row_key, position=position))
            )

    result = CheckResult(sections["VOWEL"], sections["CONSONANT"])
    for section in (result.vowel, result.consonant):
        if not section.found:
            section.issues.append(f"未找到 [{section.name}] 段。")
        elif not section.occurrences:
            section.issues.append(f"[{section.name}] 段存在，但没有读取到任何音素。")
    return result


def read_presamp_file(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise UnicodeError("文件既不是 UTF-8，也不能按 GB18030 解码。")


def clean_input_path(raw: str) -> str:
    text = raw.strip()
    quote_pairs = {('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’")}
    if len(text) >= 2 and (text[0], text[-1]) in quote_pairs:
        text = text[1:-1].strip()
    return text.strip('"\'').strip()


def resolve_input_path(raw: str, script_dir: Path | None = None) -> Path:
    cleaned = clean_input_path(raw)
    if not cleaned:
        raise ValueError("没有输入 presamp 文件路径。")
    path = Path(os.path.expandvars(os.path.expanduser(cleaned)))
    candidates = [path] if path.is_absolute() else [Path.cwd() / path]
    if script_dir is not None and not path.is_absolute():
        candidates.append(script_dir / path)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"找不到文件：{cleaned}")


def _format_occurrences(places: list[Occurrence]) -> str:
    return "；".join(
        f"第{where.line}行[{where.row_key}]第{where.position}项" for where in places
    )


def format_report(result: CheckResult, path: Path, encoding: str) -> str:
    lines: list[str] = []
    lines.append("=" * 64)
    lines.append("presamp.ini 检查报告")
    lines.append(f"文件：{path}")
    lines.append(f"读取编码：{encoding}")
    lines.append("-" * 64)
    lines.append("【段落读取结果】")
    for section in (result.vowel, result.consonant):
        status = "成功" if section.found and section.occurrences and not section.issues else "异常"
        unique_count = len(section.unique_tokens)
        duplicate_count = len(section.duplicates)
        lines.append(
            f"[{section.name}] {status}：{section.parsed_lines} 行可解析，"
            f"{len(section.occurrences)} 个音素项（去重 {unique_count} 个，"
            f"重复 {duplicate_count} 种）"
        )
        for issue in section.issues:
            lines.append(f"  ! {issue}")

    lines.append("-" * 64)
    lines.append(f"【只在 [VOWEL] 出现、不在 [CONSONANT] 出现的音素】共 {len(result.only_vowel)} 个")
    lines.append("  " + (",".join(result.only_vowel) if result.only_vowel else "（无）"))
    lines.append(
        f"【只在 [CONSONANT] 出现、不在 [VOWEL] 出现的音素】共 {len(result.only_consonant)} 个"
    )
    lines.append("  " + (",".join(result.only_consonant) if result.only_consonant else "（无）"))

    for section in (result.vowel, result.consonant):
        lines.append("-" * 64)
        duplicates = section.duplicates
        lines.append(f"【在 [{section.name}] 内重复出现的音素】共 {len(duplicates)} 种")
        if not duplicates:
            lines.append("  （无）")
            continue
        for token, places in sorted(duplicates.items()):
            lines.append(f"  - {token}：{len(places)} 次 -> {_format_occurrences(places)}")
    lines.append("=" * 64)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv:
            raw = " ".join(argv)
        else:
            print("=" * 64)
            print("presamp.ini 检查器")
            print("检查 [VOWEL] / [CONSONANT] 读取、单边音素和重复音素。")
            print("=" * 64)
            try:
                raw = input("请输入 presamp.ini 文件路径（可直接拖入文件后回车）：")
            except (EOFError, KeyboardInterrupt):
                print("\n已取消输入。")
                return 130
        path = resolve_input_path(raw, script_dir=Path(__file__).resolve().parent)
    except (ValueError, FileNotFoundError) as exc:
        print(f"错误：{exc}")
        return 2
    try:
        text, encoding = read_presamp_file(path)
    except (OSError, UnicodeError) as exc:
        print(f"错误：无法读取文件 {path}：{exc}")
        return 2

    result = analyze_presamp(text)
    print(format_report(result, path, encoding))
    if result.readable:
        print("读取检查通过：两个段落都可正常解析。")
        return 0
    print("读取检查未通过：请先处理上面标注的段落或格式问题。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
