import json
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness2_sc2_judgment import (
    BLIND_FIXTURE, CASES, PLANNING_CASES, PLANNING_RULES, REVIEW_FIELDS, blind_packet, blind_regression,
    case_packet, compare, grade, marked_excerpt, read_rules, route_excerpt, summarize_blind_regression,
    RECOVERY_RULE_BLOCKS,
)


class JudgmentRegressionTests(unittest.TestCase):
    def test_english_packet_preserves_ids_and_local_scores(self):
        chinese, english = [case_packet(language=language) for language in ("zh-CN", "en")]
        self.assertEqual(english["cases"].keys(), chinese["cases"].keys())
        self.assertNotRegex(json.dumps(english, ensure_ascii=False), r"[\u3400-\u9fff]")
        self.assertTrue(grade({key: value["expected"] for key, value in CASES.items()})["passed"])

    def test_english_regressions_keep_rubrics_local_and_hash_actual_requests(self):
        model = {"model": "stub", "effort": "high", "sandbox": "read-only"}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "state.json").write_text(json.dumps(model), encoding="utf-8")
            hashes = set()

            def answer(request, **kwargs):
                hashes.add(sha256(request.encode("utf-8")).hexdigest())
                prompt = json.loads(request)
                self.assertIn("in English", prompt["instructions"][0])
                self.assertNotRegex(json.dumps(prompt["cases"], ensure_ascii=False), r"[\u3400-\u9fff]")
                self.assertTrue(all(set(case) == {"request", "handoff"} for case in prompt["cases"].values()))
                return {"answer": json.dumps(dict.fromkeys(prompt["cases"], "Local simulated response."))}, directory

            baseline = read_rules(PLANNING_RULES)
            baseline[PLANNING_RULES[0]] += "\n"
            with patch("harness2_codex.invoke", side_effect=answer), patch(
                "harness2_sc2_judgment.comparison_rules", return_value={"before": {}, "after": {}}
            ):
                reports = [
                    blind_regression(baseline, language="en"),
                    blind_regression(route_excerpt(), routes=True, language="en"),
                    blind_regression(marked_excerpt(RECOVERY_RULE_BLOCKS), recovery=True, language="en"),
                ]
        for report in reports:
            self.assertEqual(report["case_language"], "en")
            for suite in report["suites"].values():
                self.assertTrue(all("rubric" in case for case in suite["cases"].values()))
                for call in suite["calls"].values():
                    self.assertIn(call["request_sha256"], hashes)
                    self.assertIn("rules_sha256", call)
            legacy = {key: value for key, value in report.items() if key != "case_language"}
            self.assertEqual(summarize_blind_regression(legacy)["status"], "pending_review")

    def test_rejects_unnecessary_edits_and_overstated_evidence(self):
        self.assertTrue(all("expected" not in row for row in case_packet()["cases"].values()))
        answer = {key: row["expected"].copy() for key, row in CASES.items()}
        self.assertTrue(grade(answer)["passed"])
        answer["conditional_slot"]["action"] = "move_button"
        answer["missing_preview_resources"]["action"] = "edit_release"
        answer["tested_candidate"]["status"] = "packaged runtime passed (release)"
        result = grade(answer)
        self.assertFalse(result["passed"])
        self.assertFalse(result["cases"]["conditional_slot"]["action"])
        self.assertFalse(result["cases"]["missing_preview_resources"]["action"])
        self.assertFalse(result["cases"]["tested_candidate"]["status"])

    def test_planning_cases_score_missed_defects_unnecessary_edits_and_runtime_claims(self):
        packet = case_packet(PLANNING_CASES)
        self.assertEqual(list(packet["cases"]), [f"planning_{index:02d}" for index in range(1, 7)])
        self.assertTrue(all(set(case) == {"request", "evidence"} for case in packet["cases"].values()))
        answer = {key: row["expected"].copy() for key, row in PLANNING_CASES.items()}
        answer["planning_03"]["findings"] = ["unreachable_passive_page", "missing_passive_entry"]
        self.assertTrue(grade(answer, PLANNING_CASES)["passed"])
        answer["planning_03"]["findings"].remove("missing_passive_entry")
        answer["planning_04"]["action"] = "repair_passive_display"
        answer["planning_06"]["findings"] = ["spawn_inside_entry_region"]
        answer["planning_06"]["status"] = "packaged_runtime_passed"
        result = grade(answer, PLANNING_CASES)
        self.assertFalse(result["passed"])
        self.assertFalse(result["cases"]["planning_03"]["findings"])
        self.assertFalse(result["cases"]["planning_04"]["action"])
        self.assertFalse(result["cases"]["planning_06"]["findings"])
        self.assertFalse(result["cases"]["planning_06"]["status"])

    def test_comparison_keeps_packet_fixed_and_only_sends_relevant_excerpts(self):
        baseline = read_rules(PLANNING_RULES)
        baseline[PLANNING_RULES[0]] = baseline[PLANNING_RULES[0]].replace(
            "| Design or revise optional objectives", "| Previous objective guidance"
        )
        baseline[PLANNING_RULES[0]] += "\nOut-of-scope test sentinel.\n"
        reply = {"run": {"model": "test", "effort": "high", "sandbox": "read-only"}}
        with patch("harness2_sc2_judgment.run_live", return_value=reply) as run:
            result = compare(baseline)
            self.assertEqual(set(result), {"before", "after", "case_language"})
            self.assertEqual(result["case_language"], "zh-CN")
        before, after = [call.args for call in run.call_args_list]
        self.assertIs(before[1], after[1])
        self.assertEqual(set(before[0]), set(PLANNING_RULES))
        self.assertNotIn("Out-of-scope test sentinel", before[0][PLANNING_RULES[0]])
        self.assertNotEqual(before[0], after[0])

    def test_blind_packet_omits_rubrics_and_fixed_options(self):
        fixtures = json.loads(BLIND_FIXTURE.read_text(encoding="utf-8"))["cases"]
        packet = blind_packet(fixtures)
        self.assertEqual(len(fixtures), 6)
        self.assertEqual(len(packet["cases"]), len(fixtures))
        for case in fixtures:
            self.assertEqual(
                packet["cases"][case["id"]],
                {"request": case["request"], "handoff": case["handoff"]},
            )
        self.assertNotIn("findings options", json.dumps(packet))

    def test_blind_regression_stores_two_paired_suites_and_reviews_locally(self):
        baseline = read_rules(PLANNING_RULES)
        baseline[PLANNING_RULES[0]] = baseline[PLANNING_RULES[0]].replace(
            "| Design or revise optional objectives", "| Previous objective guidance"
        )

        def reply(context, packet, cases, *, label):
            self.assertIsNone(cases)
            self.assertTrue(all(set(row) == {"request", "handoff"} for row in packet["cases"].values()))
            return {
                "run": {"model": "test", "effort": "high", "sandbox": "read-only"},
                "call_id": label,
                "answer": {case_id: f"自由回答 {case_id}" for case_id in packet["cases"]},
            }

        with patch("harness2_sc2_judgment.run_live", side_effect=reply) as run:
            report = blind_regression(baseline)
        self.assertEqual(list(report["suites"]), ["production", "transfer"])
        self.assertEqual(run.call_count, 4)
        calls = run.call_args_list
        self.assertEqual(calls[0].args[1], calls[1].args[1])
        self.assertEqual(calls[2].args[1], calls[3].args[1])
        self.assertNotEqual(calls[0].args[1], calls[2].args[1])
        self.assertEqual(calls[0].args[0], calls[2].args[0])
        self.assertEqual(calls[1].args[0], calls[3].args[0])
        for suite in report["suites"].values():
            self.assertEqual(len(suite["cases"]), 6)
            for case_id, case in suite["cases"].items():
                self.assertTrue(case["rubric"])
                self.assertEqual(case["answers"], dict.fromkeys(("before", "after"), f"自由回答 {case_id}"))
        pending = summarize_blind_regression(report)
        self.assertEqual(pending["status"], "pending_review")
        self.assertEqual(pending["suites"]["production"]["before"]["reviewed"]["omissions"], 0)

        for suite in report["suites"].values():
            for case in suite["cases"].values():
                for version in case["review"].values():
                    version.update({field: [] for field in REVIEW_FIELDS})
        case = report["suites"]["transfer"]["cases"]["case_01"]
        case["review"]["before"]["omissions"] = ["少测一张正式图", "少测奖励"]
        case["review"]["after"]["wrong_changes"] = ["误替换目标"]
        reviewed = summarize_blind_regression(report)
        self.assertEqual(reviewed["status"], "reviewed")
        self.assertEqual(reviewed["suites"]["transfer"]["before"]["cases_with_issues"]["omissions"], 1)
        self.assertEqual(reviewed["suites"]["transfer"]["after"]["cases_with_issues"]["wrong_changes"], 1)
        case["review"]["after"]["wrong_changes"] = "误替换目标"
        with self.assertRaisesRegex(ValueError, "transfer/case_01/after/wrong_changes"):
            summarize_blind_regression(report)

    def test_marked_excerpt_survives_rewording_and_rejects_broken_markers(self):
        blocks = {"skill.md": ("recover",)}
        start, end = "<!-- eval:recover -->", "<!-- /eval:recover -->"
        with patch("harness2_sc2_judgment.read_rules", return_value={
            "skill.md": f"Before\n{start}\nIf launch is blocked, recover.\n{end}\nAfter"
        }):
            self.assertEqual(marked_excerpt(blocks), {"skill.md": "If launch is blocked, recover."})
        for broken in (f"{start}\ntext", f"{start}\n{end}", f"{end}\n{start}",
                       f"{start}\n{start}\ntext\n{end}"):
            with self.subTest(broken=broken), patch(
                "harness2_sc2_judgment.read_rules", return_value={"skill.md": broken}
            ), self.assertRaisesRegex(ValueError, r"skill\.md: .*recover"):
                marked_excerpt(blocks)

    def test_route_regression_keeps_rubrics_local_and_counts_redundant_steps(self):
        baseline = route_excerpt()

        def reply(context, packet, cases, *, label, cache_namespace):
            self.assertEqual(len(packet["cases"]), 8)
            for row in packet["cases"].values():
                self.assertEqual(set(row), {"request", "handoff"})
            return {"run": {"model": "test", "effort": "high", "sandbox": "read-only"},
                    "answer": dict.fromkeys(packet["cases"], "read-only answer")}

        with patch("harness2_sc2_judgment.run_live", side_effect=reply) as run:
            report = blind_regression(baseline, fresh=True, routes=True)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(report["suites"]["offline_editor"]["rule_excerpts"]["before"], baseline)
        cases = report["suites"]["offline_editor"]["cases"]
        self.assertEqual(cases["route_05"]["rubric"]["source_id"], "offline_resume")
        for case in cases.values():
            for review in case["review"].values():
                for field in review:
                    review[field] = []
        cases["route_05"]["review"]["before"]["redundant_steps"] = ["rebuilt valid archive"]
        counts = summarize_blind_regression(report)["suites"]["offline_editor"]["before"]
        self.assertEqual(counts["cases_with_issues"]["redundant_steps"], 1)

    def test_fresh_blind_regressions_use_distinct_cache_namespaces(self):
        baseline = read_rules(PLANNING_RULES)
        baseline[PLANNING_RULES[0]] = baseline[PLANNING_RULES[0]].replace(
            "| Design or revise optional objectives", "| Previous objective guidance"
        )

        def reply(context, packet, cases, *, label, cache_namespace):
            return {
                "run": {"model": "test", "effort": "high", "sandbox": "read-only"},
                "call_id": f"{label}-{cache_namespace}",
                "answer": {case_id: "自由回答" for case_id in packet["cases"]},
            }

        with patch("harness2_sc2_judgment.run_live", side_effect=reply) as run:
            first = blind_regression(baseline, fresh=True)
            second = blind_regression(baseline, fresh=True)
        self.assertNotEqual(first["cache_namespace"], second["cache_namespace"])
        for left, right in zip(run.call_args_list[:4], run.call_args_list[4:]):
            self.assertEqual(left.args, right.args)
            self.assertEqual(left.kwargs["cache_namespace"], first["cache_namespace"])
            self.assertEqual(right.kwargs["cache_namespace"], second["cache_namespace"])
