import unittest

from global_opt import solve_global_milp
from reclist_optimizer import GenerationConfig, parse_presamp, scan_coverage


class GlobalMilpTests(unittest.TestCase):
    def test_tiny_instance_is_proven_optimal_and_reconstructed(self):
        model = parse_presamp(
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
        solved = solve_global_milp(
            model, GenerationConfig(length=3, restarts=4), time_limit=10.0, threads=1
        )
        self.assertTrue(solved.proven_optimal)
        self.assertEqual(solved.result.report["total_rows"], solved.total_dual_row_bound)
        self.assertEqual(solved.result.report["rows_saved"], solved.normal_rows - solved.result.report["total_rows"])
        cov = scan_coverage(solved.result.rows, model)
        self.assertEqual(cov.plain_cv, set(model.tokens))
        self.assertEqual(cov.transitions, {(v, c) for v in model.vowels for c in model.classes})
        self.assertTrue(set(model.pure_tokens) <= cov.start_cv)
        self.assertTrue(set(model.actual_groups) <= cov.start_c)
        self.assertTrue(set(model.vowels) <= cov.vr)
        self.assertTrue(all(len(row) == 3 and "R" not in row for row in solved.result.rows))

    def test_optional_boundary_is_rejected(self):
        model = parse_presamp("[VOWEL]\na=a=a,ba=100\n[CONSONANT]\nb=ba=0\n")
        with self.assertRaises(ValueError):
            solve_global_milp(
                model, GenerationConfig(length=3, cover_start_cv=True), time_limit=1.0
            )

    def test_end_cvr_as_cv_is_modeled_and_emits_no_cvr(self):
        from reclist_optimizer import build_oto_entries

        model = parse_presamp(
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
        solved = solve_global_milp(
            model,
            GenerationConfig(length=3, restarts=8, end_cvr_as_cv=True),
            time_limit=10.0,
            threads=1,
        )
        self.assertTrue(solved.proven_optimal)
        report = solved.result.report
        self.assertTrue(report["end_cvr_as_cv"])
        self.assertEqual(report["total_rows"], solved.total_dual_row_bound)
        cov = scan_coverage(
            solved.result.rows, model, end_cvr_as_cv=True
        )
        self.assertEqual(cov.plain_cv, set(model.tokens))
        self.assertEqual(cov.end_cv, set())
        aliases = {
            alias
            for _filename, alias, _values in build_oto_entries(
                solved.result.rows, model, end_cvr_as_cv=True
            )
        }
        self.assertTrue(set(model.tokens) <= aliases)
        self.assertFalse(any(alias.endswith("_R") for alias in aliases))

    def test_end_cvr_as_cv_conflicts_with_cover_end_cv(self):
        model = parse_presamp("[VOWEL]\na=a=a,ba=100\n[CONSONANT]\nb=ba=0\n")
        with self.assertRaises(ValueError):
            solve_global_milp(
                model,
                GenerationConfig(
                    length=3, cover_end_cv=True, end_cvr_as_cv=True
                ),
                time_limit=1.0,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
