"""Unit tests for taskqc (stdlib unittest, zero external test runner needed)."""
from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from taskqc import __version__
from taskqc.check import check_files, read_task_dir, read_task_zip
from taskqc.cli import main
from taskqc.models import to_sarif
from taskqc.passband import analyze_records, jaccard_distance, parse_input, wilson_ci
from taskqc.power import mcnemar_exact, norm_ppf, paired_analysis, planning_analysis
from taskqc.tco import analyze_vendors, generate_rfq
from taskqc.trace import audit_traces, normalize_messages, parse_jsonl

ROOT = Path(__file__).resolve().parents[1]


def good_fixture_files():
    files, hashes = read_task_dir(ROOT / "examples" / "good-task")
    return files, hashes


class CheckTests(unittest.TestCase):
    def test_good_task_passes_with_zero_findings(self):
        files, hashes = good_fixture_files()
        findings = check_files(files, hashes)
        self.assertEqual(findings, [])

    def test_bad_task_triggers_expected_rules(self):
        files, hashes = read_task_dir(ROOT / "examples" / "bad-task")
        ids = {f.rule_id for f in check_files(files, hashes)}
        expected = {"TC005", "TC006", "TC007", "TC008", "TC009", "TC010", "TC011", "TC012", "TC013", "TC014"}
        self.assertTrue(expected.issubset(ids), f"missing: {expected - ids}")

    def test_pr_and_head_sha_in_json_caught(self):
        files, hashes = good_fixture_files()
        files["meta.json"] = json.dumps({"head_commit_hash": "a" * 40})
        hashes["meta.json"] = hashlib.sha256(files["meta.json"].encode()).hexdigest()
        self.assertTrue(any(f.rule_id == "TC005" for f in check_files(files, hashes)))

    def test_zip_reader_strips_single_root_folder(self):
        import io, zipfile
        files, hashes = good_fixture_files()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for p, c in files.items():
                zf.writestr(f"my-task/{p}", c)
        zfiles, zhashes, prefix = read_task_zip(buf.getvalue())
        self.assertEqual(prefix, "my-task/")
        self.assertEqual(check_files(zfiles, zhashes), [])

    def test_sarif_structure_valid(self):
        files, hashes = read_task_dir(ROOT / "examples" / "bad-task")
        from taskqc.check import RULES
        s = json.loads(to_sarif("taskqc", check_files(files, hashes), RULES))
        self.assertEqual(s["version"], "2.1.0")
        self.assertGreater(len(s["runs"][0]["results"]), 5)


class PassbandTests(unittest.TestCase):
    def test_long_csv_merges_attempts(self):
        recs = parse_input("task_id,model,pass\nt1,m1,1\nt1,m1,0\nt1,m1,1\nt1,m1,0\nt2,m1,0\nt2,m1,0\n")
        self.assertEqual(len(recs), 2)
        self.assertAlmostEqual(recs[0]["value"], 0.5)

    def test_wide_csv_parsed(self):
        recs = parse_input("task_id,A,B\nt1,1,0\nt2,0,0\n")
        self.assertEqual(len(recs), 4)

    def test_hle8_window(self):
        # task with 3/8 = 37.5% is inside [12.5%, 62.5%]; 8/8 is saturated; 0/8 too hard
        # build csv properly
        csv_text = "task_id,model,pass\n" + "\n".join(
            f"{tid},m,{1 if i < c else 0}" for tid, c in [("ok", 3), ("easy", 8), ("hard", 0)] for i in range(8)
        )
        res = analyze_records(parse_input(csv_text), preset="hle8")
        by_id = {t["task_id"]: t for t in res["tasks"]}
        self.assertTrue(by_id["ok"]["in_band"])
        self.assertEqual(by_id["easy"]["reason"], "saturated")
        self.assertEqual(by_id["hard"]["reason"], "too_hard")
        self.assertEqual(res["grpo_signal_pct"], 33.33)

    def test_grpo_signal_none_when_single_attempt_per_model(self):
        recs = parse_input("task_id,A,B\nt1,1,0\nt2,0,1\n")
        res = analyze_records(recs, preset="code25")
        self.assertIsNone(res["grpo_signal_pct"])

    def test_code25_fixture(self):
        text = (ROOT / "examples" / "eval-code5x5.csv").read_text(encoding="utf-8")
        res = analyze_records(parse_input(text), preset="code25")
        self.assertGreater(res["in_band_count"], 30)
        self.assertLess(res["in_band_count"], 100)
        self.assertIsNotNone(res["grpo_signal_pct"])

    def test_jaccard_and_wilson(self):
        self.assertAlmostEqual(jaccard_distance([1, 1, 0], [1, 0, 1]), 0.6667)
        lo, hi = wilson_ci(0.5, 100)
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)


class TraceTests(unittest.TestCase):
    def test_openai_and_anthropic_normalization(self):
        msgs = [
            {"role": "assistant", "content": [{"type": "thinking", "thinking": "plan", "signature": "x" * 40},
                                               {"type": "tool_use", "id": "t1", "name": "bash", "input": {"command": "ls"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "file.py"}]},
        ]
        evs = normalize_messages(msgs)
        self.assertEqual(evs[0]["thinking"], 1)
        self.assertEqual(evs[0]["sig_ok"], 1)
        self.assertEqual(evs[1]["result_ids"], ["t1"])

    def test_fixture_audit_counts(self):
        traces = parse_jsonl((ROOT / "examples" / "traces.jsonl").read_text(encoding="utf-8"))
        res = audit_traces(traces)
        s = res["summary"]
        self.assertEqual(s["total"], 12)
        self.assertEqual(s["duplicates"], 1)
        self.assertEqual(s["signature_issues"], 1)
        self.assertGreater(s["saved_tokens_pct"], 20)
        dup_trace = next(r for r in res["traces"] if r["dup_of"])
        self.assertFalse(dup_trace["passed"])

    def test_paired_ratio_by_id(self):
        msgs = [{"role": "assistant", "tool_calls": [
            {"id": "a", "function": {"name": "x", "arguments": "{}"}},
            {"id": "b", "function": {"name": "y", "arguments": "{}"}},
        ]}, {"role": "tool", "tool_call_id": "a", "content": "ok"}]
        tr = [{"id": "t", "events": normalize_messages(msgs)}]
        r = audit_traces(tr)["traces"][0]
        self.assertAlmostEqual(r["pairing_rate"], 0.5)


class PowerTests(unittest.TestCase):
    def test_norm_ppf_accuracy(self):
        self.assertAlmostEqual(norm_ppf(0.975), 1.959963984540054, places=8)
        self.assertAlmostEqual(norm_ppf(0.5), 0.0, places=8)

    def test_mcnemar_symmetry_and_extremes(self):
        self.assertEqual(mcnemar_exact(0, 0), 1.0)
        self.assertAlmostEqual(mcnemar_exact(10, 0), 2 * (1 / 1024))
        self.assertAlmostEqual(mcnemar_exact(4, 6), mcnemar_exact(6, 4))

    def test_required_n_monotonic_in_delta(self):
        r2 = planning_analysis(0.6, 0.02, 0.5, 200)
        r5 = planning_analysis(0.6, 0.05, 0.5, 200)
        self.assertGreater(r2["required_n_80"], r5["required_n_80"])
        self.assertGreater(r5["power"], r2["power"])

    def test_paired_mode(self):
        r = paired_analysis(20, 5, 200)
        self.assertTrue(r["significant"])
        self.assertGreater(r["diff_pp"], 0)


class TcoTests(unittest.TestCase):
    def test_cheap_vendor_with_low_yield_loses(self):
        res = analyze_vendors([
            {"name": "cheap", "price": 120, "first_pass": 0.45, "final_yield": 0.6, "review_hours": 0.35, "qa_hourly": 300},
            {"name": "solid", "price": 200, "first_pass": 0.9, "final_yield": 0.96, "review_hours": 0.15, "qa_hourly": 300},
        ], target=1000)
        self.assertEqual(res["best"], "solid")

    def test_rfq_generator(self):
        md = generate_rfq({"pricing_unit": "accepted", "max_reworks": 3})
        self.assertIn("ACCEPTED item", md)
        self.assertIn("DataRSI", md)
        self.assertNotIn("dataRSI", md)


class CliTests(unittest.TestCase):
    def test_rules_json_and_check_exit_code(self):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["check", str(ROOT / "examples" / "bad-task"), "--fail-on", "error", "--format", "json"])
        self.assertEqual(rc, 1)
        data = json.loads(buf.getvalue())
        self.assertFalse(data["passed"])


if __name__ == "__main__":
    unittest.main()
