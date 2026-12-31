import json
import tempfile
import unittest
from pathlib import Path

from generate_reclist import main as cli_main
from reclist_optimizer import (
    GenerationConfig,
    build_oto_entries,
    generate_reclist,
    load_presamp,
    parse_exclusion_rule,
    parse_presamp,
    resolve_excluded_transitions,
    row_lower_bound_reference,
    scan_coverage,
    split_exclusion_rules,
)
from reclist_optimizer.solver import ordered_tokens_for, read_base_reclist


ROOT = Path(__file__).resolve().parents[1]
SIMPLIFIED = ROOT / "risku简化版presamp.ini"
OPTIMIZED = ROOT / "risku优化版presamp.ini"
TINY_EXCLUSION_PRESAMP = "\n".join(
    [
        "[VOWEL]",
        "aap=aap=ba,ca,pa=100",
        "i=i=i,bi=100",
        "[CONSONANT]",
        "b=ba,bi=0",
        "p=pa=0",
        "c=ca=0",
    ]
)


class PresampTests(unittest.TestCase):
    def test_simplified_model(self):
        m = load_presamp(SIMPLIFIED)
        self.assertEqual(len(m.vowels), 23)
        self.assertEqual(len(m.actual_groups), 19)
        self.assertEqual(len(m.tokens), 405)
        self.assertEqual(len(m.classes), 19)
        self.assertEqual(len(m.pure_tokens), 12)
        self.assertIn("VV", m.actual_groups)
        self.assertTrue(m.vv_fallback_added)
        self.assertEqual(m.onset_of["a"], "VV")
        self.assertEqual(sum(len(m.groups[c]) for c in m.classes), 405)
        self.assertEqual(set(m.token_vowel), set(m.tokens))
        self.assertTrue(all(m.onset_of[t] in m.classes for t in m.tokens))
        self.assertIn("VV=a,ai,an,ang,ao,e,ei,en,er,o,ong,ou=0", m.effective_text)
        self.assertEqual(parse_presamp(m.effective_text).pure_tokens, m.pure_tokens)
        pairwise = parse_presamp(m.effective_text, generate_vv=True)
        self.assertEqual(pairwise.pure_tokens, m.pure_tokens)
        self.assertNotIn("VV", pairwise.classes)
        self.assertFalse(
            any(line.strip().startswith("VV=") for line in pairwise.effective_text.splitlines())
        )

    def test_optimized_model(self):
        m = load_presamp(OPTIMIZED)
        self.assertEqual(len(m.tokens), 406)
        self.assertEqual(len(m.classes), 34)
        self.assertEqual(len(m.pure_tokens), 13)
        self.assertIn("eng", m.pure_tokens)
        self.assertEqual(len(m.actual_groups), 34)
        self.assertTrue(m.vv_fallback_added)
        self.assertEqual(m.onset_of["eng"], "VV")
        self.assertEqual(sum(len(m.groups[c]) for c in m.classes), 406)

    def test_pairwise_vv_model_does_not_use_fallback_group(self):
        for path, expected_tokens, expected_pure in (
            (SIMPLIFIED, 405, 12),
            (OPTIMIZED, 406, 13),
        ):
            m = load_presamp(path, generate_vv=True)
            self.assertEqual(len(m.tokens), expected_tokens)
            self.assertEqual(len(m.pure_tokens), expected_pure)
            self.assertTrue(m.generate_vv)
            self.assertFalse(m.vv_fallback_added)
            self.assertNotIn("VV", m.classes)
            self.assertNotIn("VV", m.actual_groups)
            for token in m.pure_tokens:
                self.assertEqual(m.onset_of[token], token)
                self.assertIn(token, m.classes)
            self.assertFalse(
                any(
                    line.strip().upper().startswith("VV=")
                    for line in m.effective_text.splitlines()
                )
            )

    def test_duplicate_vowel_rows_merge_without_changing_vowel_order(self):
        text = "\n".join(
            [
                "[VOWEL]",
                "a=A=a,ba=100",
                "i=i=i,bi=100",
                "a=A-alt=pa,ca,ba=100",
                "[CONSONANT]",
                "b=ba,bi=0",
                "p=pa=0",
                "c=ca=0",
            ]
        )
        model = parse_presamp(text)
        # The same first field ("a") is the merge key.  Generation order stays
        # in first-appearance order across the original rows.
        self.assertEqual(model.vowels, ("a", "i"))
        self.assertEqual(model.tokens, ("a", "ba", "i", "bi", "pa", "ca"))
        self.assertEqual(model.vowel_tokens["a"], ("a", "ba", "pa", "ca"))
        self.assertEqual(model.vowel_tokens["i"], ("i", "bi"))

        vowel_lines = []
        in_vowel = False
        for raw in model.effective_text.splitlines():
            stripped = raw.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                in_vowel = stripped[1:-1].strip().upper() == "VOWEL"
                continue
            if in_vowel and stripped:
                vowel_lines.append(stripped)
        self.assertEqual(
            vowel_lines,
            ["a=A=a,ba,pa,ca=100", "i=i=i,bi=100"],
        )
        self.assertNotIn("a=A-alt", model.effective_text)
        reparsed = parse_presamp(model.effective_text)
        self.assertEqual(reparsed.vowels, model.vowels)
        self.assertEqual(reparsed.vowel_tokens, model.vowel_tokens)
        self.assertEqual(set(reparsed.tokens), set(model.tokens))

        # Choosing "by VOWEL order" must not adopt the merged-row token order.
        result = generate_reclist(
            model, GenerationConfig(length=6, restarts=1, order="vowel")
        )
        self.assertEqual(
            result.rows[0], ["a", "ba", "i", "bi", "pa", "ca"]
        )

    def test_duplicate_consonant_rows_merge_without_changing_consonant_order(self):
        text = "\n".join(
            [
                "[VOWEL]",
                "a=a=ba,bi,pa,pi,bo=100",
                "[CONSONANT]",
                "b=ba,bi=0",
                "p=pa,pi=0",
                "b=bo,bi=0",
            ]
        )
        model = parse_presamp(text)
        self.assertEqual(model.consonants, ("b", "p"))
        self.assertEqual(model.consonant_tokens["b"], ("ba", "bi", "bo"))
        self.assertEqual(model.consonant_tokens["p"], ("pa", "pi"))
        self.assertEqual(
            model.consonant_cv_tokens, ("ba", "bi", "pa", "pi", "bo")
        )
        self.assertEqual(
            ordered_tokens_for(model, "consonant"),
            ["ba", "bi", "pa", "pi", "bo"],
        )

        consonant_lines = []
        in_consonant = False
        for raw in model.effective_text.splitlines():
            stripped = raw.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                in_consonant = stripped[1:-1].strip().upper() == "CONSONANT"
                continue
            if in_consonant and stripped:
                consonant_lines.append(stripped)
        self.assertEqual(
            consonant_lines,
            ["b=ba,bi,bo=0", "p=pa,pi=0"],
        )
        reparsed = parse_presamp(model.effective_text)
        self.assertEqual(reparsed.consonants, model.consonants)
        self.assertEqual(reparsed.consonant_tokens, model.consonant_tokens)

        # The duplicate row's "bo" stays in its original flattened position
        # instead of being moved directly after the first "b" row.
        result = generate_reclist(
            model, GenerationConfig(length=5, restarts=1, order="consonant")
        )
        self.assertEqual(
            result.rows[0], ["ba", "bi", "pa", "pi", "bo"]
        )

    def test_parse_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            parse_presamp("[VOWEL]\na=a\n[CONSONANT]\nb=ba=1\n")


class CoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = parse_presamp(
            "\n".join(
                [
                    "[VOWEL]",
                    "a=a=a,ba=100",
                    "i=i=i,bi=100",
                    "[CONSONANT]",
                    "b=ba,bi=0",
                ]
            )
        )

    def test_rows_with_and_without_r(self):
        rows = [
            ["a", "ba", "bi", "a", "R", "i", "bi"],
            ["a", "ba", "i", "R"],
            ["ba", "a"],
        ]
        cov = scan_coverage(rows, self.model)
        self.assertEqual(cov.start_cv, {"a", "i", "ba"})
        self.assertEqual(cov.plain_cv, {"ba", "bi"})
        self.assertEqual(cov.end_cv, {"bi", "i", "a"})
        self.assertEqual(cov.start_c, {"b", "VV"})
        self.assertEqual(
            cov.transitions,
            {("a", "b"), ("i", "VV"), ("i", "b"), ("a", "VV")},
        )
        self.assertEqual(cov.vr, {"a", "i"})

        aliases = [alias for _filename, alias, _values in build_oto_entries(rows, self.model)]
        self.assertIn("a R", aliases)
        self.assertIn("i R", aliases)
        self.assertIn("- VV", aliases)
        self.assertIn("a VV", aliases)
        self.assertNotIn("R", aliases)
        self.assertNotIn("R_R", aliases)
        self.assertNotIn("- R", aliases)
        self.assertEqual(len(aliases), len(set(aliases)))

        # A normal row needs no explicit R: both ends are implicit rest blanks.
        implicit = scan_coverage([["ba", "a"]], self.model)
        self.assertEqual(implicit.start_cv, {"ba"})
        self.assertEqual(implicit.end_cv, {"a"})
        self.assertEqual(implicit.vr, {"a"})
        implicit_aliases = [
            alias for _filename, alias, _values in build_oto_entries([["ba", "a"]], self.model)
        ]
        self.assertIn("a R", implicit_aliases)
        self.assertIn("a_R", implicit_aliases)

    def test_end_cvr_as_cv_emits_plain_aliases_without_cvr(self):
        rows = [["a", "ba", "bi", "a", "R", "i", "bi"]]
        cov = scan_coverage(rows, self.model, end_cvr_as_cv=True)
        self.assertEqual(cov.start_cv, {"a", "i"})
        self.assertEqual(cov.plain_cv, {"ba", "bi", "a"})
        self.assertEqual(cov.end_cv, set())
        self.assertEqual(cov.vr, {"a", "i"})
        aliases = {
            alias
            for _filename, alias, _values in build_oto_entries(
                rows, self.model, end_cvr_as_cv=True
            )
        }
        self.assertIn("a", aliases)
        self.assertIn("bi", aliases)
        self.assertNotIn("a_R", aliases)
        self.assertNotIn("bi_R", aliases)

        # A one-token R-separated segment is only a -CV start, not also a CV.
        singleton = scan_coverage([["ba", "R", "i"]], self.model, end_cvr_as_cv=True)
        self.assertEqual(singleton.start_cv, {"ba", "i"})
        self.assertEqual(singleton.plain_cv, set())
        self.assertEqual(singleton.end_cv, set())

        implicit = scan_coverage([["ba", "a"]], self.model, end_cvr_as_cv=True)
        self.assertEqual(implicit.plain_cv, {"a"})
        self.assertEqual(implicit.end_cv, set())
        implicit_aliases = {
            alias
            for _filename, alias, _values in build_oto_entries(
                [["ba", "a"]], self.model, end_cvr_as_cv=True
            )
        }
        self.assertIn("a", implicit_aliases)
        self.assertNotIn("a_R", implicit_aliases)


class ExclusionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = parse_presamp(TINY_EXCLUSION_PRESAMP)
        cls.pairwise = parse_presamp(TINY_EXCLUSION_PRESAMP, generate_vv=True)

    def test_rules_expand_by_v_by_c_and_exact_pair(self):
        rules = split_exclusion_rules(["V:aap，C:p", "aap=c", "aap c"])
        self.assertEqual(rules, ("V:aap", "C:p", "aap=c", "aap c"))
        self.assertEqual(parse_exclusion_rule("V:aap"), ("v", "aap", ""))
        self.assertEqual(parse_exclusion_rule("C:p"), ("c", "p", ""))
        self.assertEqual(parse_exclusion_rule("aap=c"), ("pair", "aap", "c"))
        self.assertEqual(parse_exclusion_rule("aap c"), ("pair", "aap", "c"))

        excluded = resolve_excluded_transitions(
            self.model, ("V:aap", "C:p", "aap c")
        )
        expected = {
            ("aap", cls) for cls in self.model.classes
        } | {("i", "p")}
        self.assertEqual(excluded, expected)
        self.assertIn(("aap", "VV"), excluded)
        self.assertEqual(
            resolve_excluded_transitions(self.model, "aap=p"),
            {("aap", "p")},
        )
        self.assertEqual(
            resolve_excluded_transitions(self.model, "C:VV"),
            {("aap", "VV"), ("i", "VV")},
        )

        # Pairwise VV has no fallback VV class; pure-vowel classes use token names.
        self.assertEqual(
            resolve_excluded_transitions(self.pairwise, "C:i"),
            {("aap", "i"), ("i", "i")},
        )
        with self.assertRaisesRegex(ValueError, "没有.*V 名|不存在"):
            resolve_excluded_transitions(self.model, "V:missing")
        with self.assertRaisesRegex(ValueError, "不存在"):
            resolve_excluded_transitions(self.model, "C:missing")
        with self.assertRaisesRegex(ValueError, "不存在"):
            resolve_excluded_transitions(self.pairwise, "C:VV")
        with self.assertRaisesRegex(ValueError, "无法解析"):
            parse_exclusion_rule("not-a-rule")

    def test_scan_and_oto_ignore_excluded_pairs_but_keep_cv(self):
        rows = [["ba", "i", "bi"], ["ba", "ca", "pa"]]
        excluded = {("aap", "VV"), ("aap", "c")}
        all_coverage = scan_coverage(rows, self.model)
        filtered_coverage = scan_coverage(
            rows, self.model, excluded_transitions=excluded
        )
        self.assertEqual(
            all_coverage.transitions - filtered_coverage.transitions, excluded
        )
        self.assertEqual(filtered_coverage.plain_cv, all_coverage.plain_cv)
        self.assertEqual(filtered_coverage.vr, all_coverage.vr)

        aliases = {
            alias
            for _filename, alias, _values in build_oto_entries(
                rows, self.model, excluded_transitions=excluded
            )
        }
        self.assertNotIn("aap VV", aliases)
        self.assertNotIn("aap c", aliases)
        self.assertIn("aap p", aliases)
        self.assertIn("i", aliases)
        self.assertIn("ca", aliases)

    def test_generation_drops_excluded_targets_and_aliases_not_plain_cv(self):
        rules = ("V:aap", "C:p")
        result = generate_reclist(
            self.model,
            GenerationConfig(
                length=4, restarts=8, excluded_vc=rules
            ),
        )
        excluded = resolve_excluded_transitions(self.model, rules)
        required = {(v, c) for v in self.model.vowels for c in self.model.classes}
        self.assertEqual(result.excluded_transitions, excluded)
        self.assertEqual(result.coverage.plain_cv, set(self.model.tokens))
        self.assertEqual(result.coverage.transitions, required - excluded)
        self.assertEqual(
            result.report["required"]["transitions_vc_vv"],
            len(required - excluded),
        )
        self.assertEqual(
            result.report["required"]["transitions_before_exclusion"],
            len(required),
        )
        self.assertEqual(result.report["excluded_vc"]["rules"], list(rules))
        self.assertEqual(result.report["excluded_vc"]["pair_count"], 5)
        aliases = {
            alias
            for _filename, alias, _values in build_oto_entries(
                result.rows,
                self.model,
                excluded_transitions=result.excluded_transitions,
            )
        }
        for token in self.model.tokens:
            self.assertIn(token, aliases)
        for vowel, cls in excluded:
            self.assertNotIn(f"{vowel} {cls}", aliases)
        self.assertIn("i VV", aliases)
        report = result.report["excluded_vc"]
        self.assertLessEqual(
            report["incidental_pair_count"], report["pair_count"]
        )
        self.assertEqual(
            {tuple(pair) for pair in report["incidental_pairs"]}
            - set(excluded),
            set(),
        )

    def test_excluded_outgoing_includes_pairwise_vv_class(self):
        rules = ("V:aap",)
        result = generate_reclist(
            self.pairwise,
            GenerationConfig(length=4, restarts=6, excluded_vc=rules),
        )
        excluded = resolve_excluded_transitions(self.pairwise, rules)
        self.assertEqual(
            excluded, {("aap", cls) for cls in self.pairwise.classes}
        )
        self.assertIn(("aap", "i"), excluded)
        self.assertEqual(result.coverage.plain_cv, set(self.pairwise.tokens))
        aliases = {
            alias
            for _filename, alias, _values in build_oto_entries(
                result.rows,
                self.pairwise,
                excluded_transitions=result.excluded_transitions,
            )
        }
        for cls in self.pairwise.classes:
            self.assertNotIn(f"aap {cls}", aliases)
        for token in self.pairwise.tokens:
            self.assertIn(token, aliases)

        reference = row_lower_bound_reference(
            self.model,
            GenerationConfig(length=4, excluded_vc=rules),
        )
        self.assertEqual(
            reference["constraints"]["transitions"]["required"],
            len(self.model.vowels) * len(self.model.classes) - 4,
        )
        self.assertEqual(
            reference["constraints"]["transitions"]["row_lower_bound"],
            (reference["constraints"]["transitions"]["required"] + 2) // 3,
        )
        self.assertEqual(reference["excluded_transition_pair_count"], 4)


class SolverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.simplified = load_presamp(SIMPLIFIED)
        cls.optimized = load_presamp(OPTIMIZED)

    def _assert_core(self, model, result, allow_multi_r=False):
        cov = result.coverage
        self.assertEqual(cov.plain_cv, set(model.tokens))
        self.assertEqual(
            cov.transitions,
            {(v, g) for v in model.vowels for g in model.classes},
        )
        self.assertEqual(cov.start_c, set(model.actual_groups))
        self.assertTrue(set(model.pure_tokens) <= cov.start_cv)
        self.assertEqual(cov.vr, set(model.vowels))
        for row in result.rows:
            self.assertLessEqual(len(row), result.report["length"])
            self.assertTrue(row)
            self.assertNotEqual(row[0], "R")
            self.assertNotEqual(row[-1], "R")
            if not allow_multi_r:
                # Core rows are pure normal sequences; the VR coverage comes
                # from the implicit end boundary, never a written trailing _R.
                self.assertEqual(row.count("R"), 0)

    def test_mathematical_reference_is_a_strict_lower_bound(self):
        reference = row_lower_bound_reference(
            self.simplified, GenerationConfig(length=8)
        )
        self.assertFalse(reference["is_exact_optimum"])
        self.assertEqual(reference["rows_lower_bound"], 68)
        self.assertEqual(
            reference["constraints"]["plain_cv"],
            {"required": 405, "capacity_per_row": 6, "row_lower_bound": 68},
        )
        pairwise = load_presamp(SIMPLIFIED, generate_vv=True)
        self.assertEqual(
            row_lower_bound_reference(pairwise, GenerationConfig(length=8))[
                "rows_lower_bound"
            ],
            99,
        )
        optimized_pairwise = load_presamp(OPTIMIZED, generate_vv=True)
        self.assertEqual(
            row_lower_bound_reference(
                optimized_pairwise, GenerationConfig(length=3)
            )["rows_lower_bound"],
            529,
        )
        start_only = row_lower_bound_reference(
            self.simplified,
            GenerationConfig(length=8, cover_start_cv=True),
        )
        self.assertEqual(start_only["rows_lower_bound"], 102)
        self.assertTrue(start_only["allows_explicit_r"])
        both = row_lower_bound_reference(
            self.simplified,
            GenerationConfig(length=8, cover_start_cv=True, cover_end_cv=True),
        )
        self.assertEqual(both["rows_lower_bound"], 131)
        self.assertEqual(
            both["constraints"]["optional_end_cv"],
            {"required": 393, "capacity_per_row": 3, "row_lower_bound": 131},
        )
        ending_as_cv = row_lower_bound_reference(
            self.simplified,
            GenerationConfig(length=8, end_cvr_as_cv=True),
        )
        self.assertEqual(ending_as_cv["rows_lower_bound"], 63)
        self.assertEqual(
            ending_as_cv["constraints"]["plain_cv"],
            {"required": 405, "capacity_per_row": 7, "row_lower_bound": 58},
        )

    def test_simplified_core_beats_legacy_and_is_complete(self):
        result = generate_reclist(
            self.simplified, GenerationConfig(length=8, restarts=4)
        )
        self._assert_core(self.simplified, result)
        self.assertLess(result.report["total_rows"], 174)
        self.assertEqual(result.report["optional_boundary_rows"], 0)
        self.assertEqual(result.generated_row_count, result.report["total_rows"])
        entries = build_oto_entries(result.rows, self.simplified)
        self.assertEqual(len(entries), len({alias for _, alias, _ in entries}))
        self.assertGreaterEqual(len({alias for _, alias, _ in entries if alias.endswith(" R")}), 23)
        aliases = {alias for _, alias, _ in entries}
        for token in self.simplified.pure_tokens:
            self.assertIn("- " + token, aliases)
        self.assertIn("a VV", aliases)
        self.assertNotIn("a ai", aliases)
        self.assertEqual(result.report["vv_mode"], "fallback_group")
        self.assertTrue(result.report["vv_fallback_group_added"])

    def test_pairwise_vv_mode_generates_specific_pairs_and_pure_starts(self):
        model = load_presamp(SIMPLIFIED, generate_vv=True)
        result = generate_reclist(
            model, GenerationConfig(length=8, restarts=4)
        )
        self._assert_core(model, result)
        aliases = {alias for _, alias, _ in build_oto_entries(result.rows, model)}
        for token in model.pure_tokens:
            self.assertIn("- " + token, aliases)
        self.assertIn("a ai", aliases)
        self.assertIn("an ang", aliases)
        self.assertNotIn("a VV", aliases)
        self.assertEqual(result.report["vv_mode"], "pairwise")
        self.assertFalse(result.report["vv_fallback_group_added"])
        no_vv = generate_reclist(
            load_presamp(SIMPLIFIED), GenerationConfig(length=8, restarts=4)
        )
        self.assertGreater(result.report["total_rows"], no_vv.report["total_rows"])

    def test_end_cvr_as_cv_uses_plain_aliases_and_never_emits_cvr(self):
        baseline = generate_reclist(
            self.simplified, GenerationConfig(length=8, restarts=4)
        )
        result = generate_reclist(
            self.simplified,
            GenerationConfig(length=8, restarts=4, end_cvr_as_cv=True),
        )
        self._assert_core(self.simplified, result)
        self.assertTrue(result.report["end_cvr_as_cv"])
        self.assertEqual(result.coverage.end_cv, set())
        self.assertEqual(result.coverage.plain_cv, set(self.simplified.tokens))
        entries = build_oto_entries(
            result.rows, self.simplified, end_cvr_as_cv=True
        )
        aliases = {alias for _filename, alias, _values in entries}
        self.assertFalse(any(alias.endswith("_R") for alias in aliases))
        self.assertTrue(set(self.simplified.tokens) <= aliases)
        for token in self.simplified.pure_tokens:
            self.assertIn("- " + token, aliases)
        self.assertLess(
            result.report["total_rows"], baseline.report["total_rows"]
        )
        lower_bound = result.report["mathematical_reference"]["rows_lower_bound"]
        self.assertEqual(lower_bound, 63)
        self.assertLessEqual(lower_bound, result.report["total_rows"])

    def test_end_cvr_as_cv_works_with_start_boundaries_and_base_rows(self):
        result = generate_reclist(
            self.simplified,
            GenerationConfig(
                length=8,
                restarts=3,
                cover_start_cv=True,
                end_cvr_as_cv=True,
            ),
        )
        self._assert_core(self.simplified, result, allow_multi_r=True)
        self.assertEqual(result.coverage.start_cv, set(self.simplified.tokens))
        self.assertEqual(result.coverage.end_cv, set())
        aliases = {
            alias
            for _filename, alias, _values in build_oto_entries(
                result.rows, self.simplified, end_cvr_as_cv=True
            )
        }
        self.assertFalse(any(alias.endswith("_R") for alias in aliases))

        base = result.rows[:10]
        from_base = generate_reclist(
            self.simplified,
            GenerationConfig(length=8, restarts=3, end_cvr_as_cv=True),
            base_rows=base,
        )
        self.assertEqual(from_base.rows[:10], base)
        self._assert_core(self.simplified, from_base)
        self.assertEqual(from_base.coverage.end_cv, set())

    def test_end_cvr_as_cv_conflicts_with_cover_end_cv(self):
        with self.assertRaises(ValueError):
            generate_reclist(
                self.simplified,
                GenerationConfig(
                    length=8,
                    restarts=1,
                    cover_end_cv=True,
                    end_cvr_as_cv=True,
                ),
            )

    def test_vowel_order_prefix_then_random_supplement(self):
        model = load_presamp(SIMPLIFIED)
        ordered = ordered_tokens_for(model, "vowel")
        self.assertEqual(ordered, list(model.tokens))
        self.assertEqual(ordered[:3], ["a", "ba", "pa"])
        result = generate_reclist(
            model, GenerationConfig(length=8, restarts=3, order="vowel")
        )
        self._assert_core(model, result)
        self.assertEqual(result.report["order"], "vowel")
        prefix_row_count = (len(ordered) + 7) // 8
        prefix_rows = result.rows[:prefix_row_count]
        self.assertTrue(all(len(row) == 8 for row in prefix_rows))
        flattened = [token for row in prefix_rows for token in row]
        self.assertEqual(flattened[:len(ordered)], ordered)
        self.assertGreaterEqual(len(result.rows), prefix_row_count)

    def test_consonant_order_uses_consonant_section_not_pure_vowels(self):
        model = load_presamp(SIMPLIFIED)
        ordered = ordered_tokens_for(model, "consonant")
        self.assertEqual(ordered[:3], ["zha", "zhang", "zhao"])
        self.assertTrue(set(model.pure_tokens).isdisjoint(ordered))
        result = generate_reclist(
            model, GenerationConfig(length=8, restarts=2, order="consonant")
        )
        self._assert_core(model, result)
        self.assertEqual(result.report["order"], "consonant")
        self.assertEqual(result.rows[0], ordered[:8])

    def test_optimized_core_beats_legacy_and_is_complete(self):
        result = generate_reclist(
            self.optimized, GenerationConfig(length=8, restarts=4)
        )
        self._assert_core(self.optimized, result)
        self.assertLess(result.report["total_rows"], 145)

    def test_optional_boundary_coverage(self):
        result = generate_reclist(
            self.simplified,
            GenerationConfig(
                length=8, restarts=4, cover_start_cv=True, cover_end_cv=True
            ),
        )
        self._assert_core(self.simplified, result, allow_multi_r=True)
        self.assertEqual(result.coverage.start_cv, set(self.simplified.tokens))
        end_targets = set(self.simplified.tokens) - set(self.simplified.pure_tokens)
        self.assertTrue(end_targets <= result.coverage.end_cv)
        self.assertGreater(result.report["optional_boundary_rows"], 0)
        self.assertEqual(
            result.report["mathematical_reference"]["rows_lower_bound"], 131
        )
        optional_rows = result.rows[result.report["core_rows_including_base"]:]
        self.assertEqual(len(optional_rows), result.report["optional_boundary_rows"])
        for row in optional_rows:
            self.assertNotIn(
                self.simplified.tokens[0],
                row,
                "可选边界行不应使用无关的 a 作为占位填充",
            )
            segments: list[list[str]] = [[]]
            for token in row:
                if token == "R":
                    segments.append([])
                else:
                    segments[-1].append(token)
            self.assertTrue(all(1 <= len(segment) <= 2 for segment in segments), row)

    def test_optional_start_only_and_end_only(self):
        start_only = generate_reclist(
            self.simplified,
            GenerationConfig(length=8, restarts=4, cover_start_cv=True),
        )
        self.assertEqual(start_only.coverage.start_cv, set(self.simplified.tokens))
        for row in start_only.rows[start_only.report["core_rows_including_base"]:]:
            self.assertEqual(row[1::2], ["R"] * (len(row) // 2), row)
        end_only = generate_reclist(
            self.simplified,
            GenerationConfig(length=8, restarts=4, cover_end_cv=True),
        )
        end_targets = set(self.simplified.tokens) - set(self.simplified.pure_tokens)
        self.assertTrue(end_targets <= end_only.coverage.end_cv)
        for result in (start_only, end_only):
            optional_rows = result.rows[result.report["core_rows_including_base"]:]
            self.assertTrue(optional_rows)
            self.assertTrue(
                all(self.simplified.tokens[0] not in row for row in optional_rows)
            )

    def test_base_rows_are_preserved_and_not_duplicated(self):
        first = generate_reclist(
            self.simplified, GenerationConfig(length=8, restarts=4)
        )
        base = first.rows[:10]
        second = generate_reclist(
            self.simplified,
            GenerationConfig(length=8, restarts=4),
            base_rows=base,
        )
        self.assertEqual(second.rows[:10], base)
        self.assertEqual(second.base_row_count, 10)
        self.assertIsNone(second.report["mathematical_reference"])
        self._assert_core(self.simplified, second)
        self.assertLessEqual(second.report["total_rows"], first.report["total_rows"] + 2)

        complete = generate_reclist(
            self.simplified,
            GenerationConfig(length=8, restarts=1),
            base_rows=first.rows,
        )
        self.assertEqual(complete.rows, first.rows)
        self.assertEqual(complete.generated_row_count, 0)

    def test_base_reader_validates_tokens(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            path = Path(tmp) / "base.txt"
            path.write_text("_a_ba\n\n_bi_unknown\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_base_reclist(path, self.simplified)
            path.write_text("_a_ba_R\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_base_reclist(path, self.simplified)
            path.write_text("_R_a_ba\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_base_reclist(path, self.simplified)

    def test_lengths_other_than_eight(self):
        for length in (6, 9):
            result = generate_reclist(
                self.simplified,
                GenerationConfig(length=length, restarts=3),
            )
            self._assert_core(self.simplified, result)

    def test_cli_writes_outputs_and_report(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
            out = Path(tmp) / "out"
            code = cli_main(
                [
                    "--preset",
                    "simplified",
                    "--length",
                    "8",
                    "--restarts",
                    "3",
                    "--output-dir",
                    str(out),
                    "--quiet",
                ]
            )
            self.assertEqual(code, 0)
            lines = (out / "Reclist.txt").read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines)
            self.assertTrue(all(line.startswith("_") for line in lines))
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["total_rows"], len(lines))
            self.assertEqual(report["coverage"]["plain_cv"], 405)
            self.assertEqual(report["coverage"]["transitions_vc_vv"], 437)
            self.assertEqual(report["coverage"]["pure_starts"], 12)
            self.assertEqual(report["coverage"]["vr"], 23)
            self.assertEqual(report["oto_entries"], len((out / "oto.ini").read_text(encoding="utf-8").splitlines()))
            effective = (out / "presamp_effective.ini").read_text(encoding="utf-8")
            self.assertIn("VV=a,ai,an,ang,ao,e,ei,en,er,o,ong,ou=0", effective)
            self.assertEqual(report["vv_mode"], "fallback_group")


if __name__ == "__main__":
    unittest.main(verbosity=2)
