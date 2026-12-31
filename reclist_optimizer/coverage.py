"""Independent alias/coverage calculation, kept compatible with Rec_oto."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .presamp import PhonemeModel


@dataclass
class Coverage:
    start_cv: set[str]
    plain_cv: set[str]
    end_cv: set[str]
    start_c: set[str]
    transitions: set[tuple[str, str]]
    vr: set[str]


def scan_coverage(
    rows: Iterable[list[str] | tuple[str, ...]],
    model: PhonemeModel,
    *,
    end_cvr_as_cv: bool = False,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
) -> Coverage:
    """Scan generated aliases.

    By default a non-initial token at the end of a row/R-separated segment
    produces a ``CV_R`` (CVR) alias.  With ``end_cvr_as_cv`` it produces the
    ordinary ``CV`` alias instead and no CVR alias is counted.
    """

    start_cv: set[str] = set()
    plain_cv: set[str] = set()
    end_cv: set[str] = set()
    start_c: set[str] = set()
    transitions: set[tuple[str, str]] = set()
    vr: set[str] = set()
    actual = set(model.actual_groups)
    excluded = set(excluded_transitions)
    for row in rows:
        phones = list(row)
        n = len(phones)
        for i, phone in enumerate(phones):
            if phone not in model.token_vowel and phone != "R":
                raise ValueError(f"录音行含未知音素：{phone!r}")
            if phone == "R":
                continue
            prev = phones[i - 1] if i > 0 else None
            nxt = phones[i + 1] if i + 1 < n else None
            if i == 0 or prev == "R":
                start_cv.add(phone)
                if i == 0 and model.onset_of[phone] in actual:
                    start_c.add(model.onset_of[phone])
            elif i == n - 1 or nxt == "R":
                if end_cvr_as_cv:
                    plain_cv.add(phone)
                else:
                    end_cv.add(phone)
            else:
                plain_cv.add(phone)
            if nxt == "R":
                vr.add(model.token_vowel[phone])
            # The end of every row is an implicit R/rest boundary.  No "_R"
            # token needs to be written in Reclist.txt for this ending.
            if i == n - 1:
                vr.add(model.token_vowel[phone])
        for i in range(n - 1):
            left, right = phones[i], phones[i + 1]
            if left != "R" and right != "R":
                pair = (model.token_vowel[left], model.onset_of[right])
                if pair not in excluded:
                    transitions.add(pair)
    return Coverage(start_cv, plain_cv, end_cv, start_c, transitions, vr)


def build_oto_entries(
    rows: Iterable[list[str] | tuple[str, ...]],
    model: PhonemeModel,
    *,
    end_cvr_as_cv: bool = False,
    excluded_transitions: frozenset[tuple[str, str]] = frozenset(),
):
    """Return ordered unique (filename, alias, pipe-values) entries.

    The emitted alias set and ordering follow the original Rec_oto routine,
    including its immediate-left context rules for R-separated segments.  R is
    a control token, so it is skipped when emitting CV aliases.  Both ends of
    a row are implicit R/rest boundaries; the end boundary is materialised as
    a V R alias even when Reclist.txt does not contain an explicit "_R".
    """

    seen: set[str] = set()
    result = []
    excluded = set(excluded_transitions)

    def emit(filename, alias, values):
        if alias not in seen:
            seen.add(alias)
            result.append((filename, alias, values))

    for row in rows:
        phones = list(row)
        filename = "_" + "_".join(phones) + ".wav"
        n = len(phones)
        for i, phone in enumerate(phones):
            if phone != "R" and phone not in model.token_vowel:
                raise ValueError(f"录音行含未知音素：{phone!r}")
            if phone == "R":
                continue
            if i == 0 or phones[i - 1] == "R":
                alias = "- " + phone
            elif i == n - 1 or phones[i + 1] == "R":
                alias = phone if end_cvr_as_cv else phone + "_R"
            else:
                alias = phone
            emit(filename, alias, f"{i},{i},{i},{i},{i}")

        for i in range(n - 1):
            left, right = phones[i], phones[i + 1]
            values = f"{i}00,{i}00,{i}00,{i}00,{i}00"
            if left == "R":
                continue
            if i == 0:
                emit(filename, "- " + model.onset_of[left], values)
            elif i == n - 1 or right == "R":
                if left != "R":
                    emit(filename, model.token_vowel[left] + " R", values)
            else:
                pair = (model.token_vowel[left], model.onset_of[right])
                if pair not in excluded:
                    emit(
                        filename,
                        model.token_vowel[left] + " " + model.onset_of[right],
                        values,
                    )

        for i in range(n - 1):
            left, right = phones[i], phones[i + 1]
            if left == "R":
                continue
            right_onset = "R" if right == "R" else model.onset_of[right]
            values = f"{i}00,{i}00,{i}00,{i}00,{i}00"
            if right != "R" and (model.token_vowel[left], right_onset) in excluded:
                continue
            emit(filename, model.token_vowel[left] + " " + right_onset, values)

        # The boundary after the last token is an implicit R.  Materialise its
        # V R alias here even though "_R" is not present in the recording row.
        if phones and phones[-1] != "R":
            i = n - 1
            values = f"{i}00,{i}00,{i}00,{i}00,{i}00"
            emit(filename, model.token_vowel[phones[-1]] + " R", values)
    return result
