#!/usr/bin/env python3
"""Stdlib tests for the reviewed bank-facts pipeline. Run: python3 scripts/test_bank_facts.py"""
from __future__ import annotations

import copy
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factlib as F  # noqa: E402
import fact_ops  # noqa: E402
import fact_agents  # noqa: E402
import build_bank_facts  # noqa: E402
import eval_bank_facts  # noqa: E402

SCHEMA = {
    "schema": 1,
    "version": "test",
    "categories": ["private", "foreign", "rrb", "coop"],
    "fields": {
        "headquarters": {"label": "Headquarters", "type": "text", "required": ["*"], "optional": [], "ttl_days": 730},
        "md_ceo": {"label": "MD / CEO", "type": "text", "required": ["*"], "optional": [], "ttl_days": 365},
        "parent_or_sponsor": {"label": "Parent", "type": "text", "required": ["rrb", "foreign"], "optional": ["*"], "ttl_days": 730},
        "registration_number": {"label": "Registration", "type": "text", "required": ["coop"], "optional": [], "ttl_days": 1825},
        "dicgc_insured": {"label": "DICGC", "type": "boolean", "required": ["*"], "optional": [], "ttl_days": 365},
        "ownership": {"label": "Ownership", "type": "enum", "values": ["government", "private", "cooperative", "foreign", "joint"], "required": ["*"], "optional": [], "ttl_days": 730},
        "established": {"label": "Established", "type": "date_year", "required": ["*"], "optional": [], "ttl_days": 730},
        "former_names": {"label": "Former names", "type": "list", "required": [], "optional": ["*"], "ttl_days": 1825},
    },
    "evidence": {"min_sources": 1, "max_quote_chars": 600},
}
BANK = {"id": "example-bank", "name": "Example Bank Limited", "category": "private", "ifsc_codes": ["EXBK"], "apexes": ["examplebank.bank.in"]}


def src():
    return {
        "url": "https://examplebank.bank.in/about-us",
        "publisher": "Example Bank",
        "title": "About us",
        "published_at": "2026-01-01",
        "accessed_at": "2026-12-28",
        "quote": "Example Bank Limited is headquartered in Sample City, Sample State.",
    }


def scout(claims=None, identity=True):
    return {
        "schema": 1, "role": "scout", "agent_version": "fact-scout@test", "run_id": "scout-001",
        "bank_id": BANK["id"], "generated_at": "2026-12-28T00:00:00Z",
        "identity_check": {"ok": identity, "anchors": ["ifsc:EXBK"], "notes": ""},
        "claims": claims if claims is not None else [
            {"field": "headquarters", "value": "Sample City, Sample State", "as_of": "2026-12-28", "sources": [src()], "notes": ""}
        ],
        "not_found": [], "notes": "",
    }


def verifier(role_run="verify-a-001", verdict="confirm", value="Sample City, Sample State", identity=True):
    v = {"field": "headquarters", "verdict": verdict, "identity_ok": identity, "notes": "checked"}
    if verdict == "confirm":
        v.update({"value": value, "sources": [src()]})
    return {
        "schema": 1, "role": "verifier", "agent_version": "fact-verifier@test", "run_id": role_run,
        "bank_id": BANK["id"], "generated_at": "2026-12-28T00:00:00Z",
        "verdicts": [v], "new_claims": [], "notes": "",
    }


def review(decision="accept", basis="independently-confirmed", value="Sample City, Sample State"):
    d = {"field": "headquarters", "decision": decision, "reason": "Source checked in this run."}
    if decision == "accept":
        d.update({"basis": basis, "value": value, "reviewed_at": "2026-12-28"})
    return {
        "schema": 1, "role": "reviewer", "agent_version": "fact-reviewer@test", "run_id": "review-001",
        "bank_id": BANK["id"], "generated_at": "2026-12-28T00:00:00Z", "decisions": [d], "notes": "",
    }


class GateTests(unittest.TestCase):
    def adjudicate(self, s, va, vb, rv):
        rv = dict(rv)
        rv["_bundle"] = "test-bundle"
        return F.adjudicate(s, va, vb, rv, BANK, SCHEMA)

    def test_two_confirming_passes_accepted_independently(self):
        acc, events, errs = self.adjudicate(scout(), verifier("verify-a-001"), verifier("verify-b-001"), review())
        self.assertEqual(errs, [])
        self.assertEqual(len(acc), 1)
        self.assertEqual(acc[0]["basis"], "independently-confirmed")
        self.assertEqual(acc[0]["review_after"], "2028-12-27")
        self.assertEqual(len(acc[0]["sources"]), 1)

    def test_one_abstain_still_two_pass_confirmation(self):
        acc, _, errs = self.adjudicate(scout(), verifier("verify-a-001"), verifier("verify-b-001", "abstain"), review())
        self.assertEqual(errs, [])
        self.assertEqual(acc[0]["basis"], "independently-confirmed")

    def test_no_verifier_confirm_cannot_be_called_independent(self):
        acc, _, errs = self.adjudicate(scout(), verifier("verify-a-001", "abstain"), verifier("verify-b-001", "abstain"), review())
        self.assertTrue(errs)
        self.assertEqual(acc, [])

    def test_no_verifier_confirm_can_be_official_source(self):
        acc, _, errs = self.adjudicate(scout(), verifier("verify-a-001", "abstain"), verifier("verify-b-001", "abstain"), review(basis="official-source"))
        self.assertEqual(errs, [])
        self.assertEqual(acc[0]["basis"], "official-source")

    def test_verifier_reject_blocks_accept(self):
        acc, events, errs = self.adjudicate(scout(), verifier("verify-a-001"), verifier("verify-b-001", "reject"), review())
        self.assertTrue(errs)
        self.assertEqual(acc, [])
        self.assertTrue(any(e["decision"] == "invalid-accept" for e in events))

    def test_identity_false_blocks_accept(self):
        acc, _, errs = self.adjudicate(scout(), verifier("verify-a-001", "confirm", identity=False), verifier("verify-b-001", "abstain"), review())
        # Verifier validation itself rejects a confirmation with identity_ok=false.
        self.assertTrue(errs)
        self.assertEqual(acc, [])
        acc, _, errs = self.adjudicate(scout(), verifier("verify-a-001", "abstain"), verifier("verify-b-001", "confirm", identity=False), review(basis="official-source"))
        self.assertTrue(errs)

    def test_scout_identity_false_blocks(self):
        acc, _, errs = self.adjudicate(scout(identity=False), verifier("verify-a-001"), verifier("verify-b-001"), review())
        self.assertTrue(errs)
        self.assertEqual(acc, [])

    def test_run_ids_must_be_distinct(self):
        _, _, errs = self.adjudicate(scout(), verifier("scout-001"), verifier("verify-b-001"), review())
        self.assertTrue(errs)
        _, _, errs = self.adjudicate(scout(), verifier("verify-a-001"), verifier("verify-b-001"), review())
        rv = review(); rv["run_id"] = "verify-a-001"
        _, _, errs = self.adjudicate(scout(), verifier("verify-a-001"), verifier("verify-b-001"), rv)
        self.assertTrue(errs)

    def test_accept_cannot_change_value(self):
        _, _, errs = self.adjudicate(scout(), verifier("verify-a-001"), verifier("verify-b-001"), review(value="Other City"))
        self.assertTrue(errs)

    def test_coop_registration_applicability(self):
        self.assertEqual(F.applicable_fields(SCHEMA, "coop").get("registration_number"), "required")
        self.assertNotIn("registration_number", F.applicable_fields(SCHEMA, "private"))
        claim = {"field": "registration_number", "value": "X-1", "as_of": "2026-12-28", "sources": [src()]}
        bad = scout([claim])
        with self.assertRaises(F.FactError):
            F.validate_scout(bad, BANK, SCHEMA)

    def test_value_validation(self):
        self.assertTrue(F.validate_value("dicgc_insured", True, SCHEMA))
        self.assertEqual(F.validate_value("established", "1994", SCHEMA), "1994")
        with self.assertRaises(F.FactError):
            F.validate_value("established", "30-08-1994", SCHEMA)
        with self.assertRaises(F.FactError):
            F.validate_value("ownership", "public", SCHEMA)
        with self.assertRaises(F.FactError):
            F.validate_value("headquarters", "Line one\nLine two", SCHEMA)
        with self.assertRaises(F.FactError):
            F.validate_value("former_names", [], SCHEMA)
        self.assertEqual(F.validate_value("former_names", ["Old Name"], SCHEMA), ["Old Name"])

    def test_private_source_host_rejected(self):
        s = scout()
        s["claims"][0]["sources"][0]["url"] = "http://127.0.0.1/about"
        with self.assertRaises(F.FactError):
            F.validate_scout(s, BANK, SCHEMA)


class BuildAndApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "master").mkdir()
        (self.root / "data").mkdir()
        (self.root / "cache").mkdir()
        F.write_json(self.root / "master" / "active-banks.json", {"schema": 1, "snapshot": "2026-12-28", "banks": [BANK]})
        F.write_json(self.root / "master" / "bank-facts-schema.json", SCHEMA)
        self.patches = [
            mock.patch.object(F, "ROOT", self.root), mock.patch.object(F, "MASTER", self.root / "master"),
            mock.patch.object(F, "DATA", self.root / "data"), mock.patch.object(F, "CACHE", self.root / "cache"),
            mock.patch.object(F, "SCHEMA_PATH", self.root / "master" / "bank-facts-schema.json"),
            mock.patch.object(F, "FACTS_DIR", self.root / "master" / "bank-facts"),
            mock.patch.object(F, "LOG_PATH", self.root / "master" / "bank-facts-log.json"),
            mock.patch.object(F, "BUNDLE_ROOT", self.root / "cache" / "fact-bundles"),
            mock.patch.object(F, "LEDGER_PATH", self.root / "cache" / "bank-facts" / "sources.json"),
            mock.patch.object(F, "SNAPSHOT_DIR", self.root / "cache" / "bank-facts" / "snapshots"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_apply_bundle_and_build_public_data(self):
        bundle = self.root / "cache" / "fact-bundles" / BANK["id"] / "2026-12-28-01"
        for name, obj in (("scout.json", scout()), ("verifier-a.json", verifier("verify-a-001")), ("verifier-b.json", verifier("verify-b-001", "abstain")), ("review.json", review())):
            F.write_json(bundle / name, obj)
        rc = fact_ops.cmd_apply(type("A", (), {"bundle": str(bundle), "log_holds": False, "rebuild": False})())
        self.assertEqual(rc, 0)
        canon = F.load_bank_facts(BANK["id"])
        self.assertIn("headquarters", canon["facts"])
        self.assertEqual(canon["facts"]["headquarters"]["value"], "Sample City, Sample State")
        self.assertEqual(canon["facts"]["headquarters"]["revision"], 1)
        self.assertIn("review", canon["facts"]["headquarters"]["review"]["bundle_hashes"])
        ledger = F.load_ledger()
        self.assertIn("https://examplebank.bank.in/about-us", ledger["sources"])
        self.assertEqual(build_bank_facts.main(), 0)
        pub = F.load_json(self.root / "data" / "bank-facts.json")
        self.assertIn(BANK["id"], pub["banks"])
        self.assertEqual(pub["banks"][BANK["id"]]["facts"]["headquarters"]["basis"], "independently-confirmed")
        self.assertFalse(pub["banks"][BANK["id"]]["facts"]["headquarters"]["stale"])

    def test_source_check_flags_change_and_plan_queues_it(self):
        bundle = self.root / "cache" / "fact-bundles" / BANK["id"] / "2026-12-28-01"
        for name, obj in (("scout.json", scout()), ("verifier-a.json", verifier("verify-a-001")), ("verifier-b.json", verifier("verify-b-001")), ("review.json", review())):
            F.write_json(bundle / name, obj)
        fact_ops.cmd_apply(type("A", (), {"bundle": str(bundle), "log_holds": False, "rebuild": False})())
        calls = iter([(200, b"first version", {}), (200, b"changed page", {}), (200, b"changed page", {})])
        with mock.patch.object(fact_ops, "_fetch", side_effect=lambda *a, **k: next(calls)):
            self.assertEqual(fact_ops.cmd_source_check(type("A", (), {"all": True, "url": None, "limit": 0, "max_age_days": 7, "timeout": 1})()), 0)
            self.assertEqual(fact_ops.cmd_source_check(type("A", (), {"all": True, "url": None, "limit": 0, "max_age_days": 7, "timeout": 1})()), 0)
            # A repeated unchanged fetch must not erase a pending triage item.
            self.assertEqual(fact_ops.cmd_source_check(type("A", (), {"all": True, "url": None, "limit": 0, "max_age_days": 7, "timeout": 1})()), 0)
        ledger = F.load_ledger()
        self.assertTrue(ledger["sources"]["https://examplebank.bank.in/about-us"]["pending_change"])
        plan = fact_ops._due_fields(BANK, F.load_bank_facts(BANK["id"]), SCHEMA, ledger, "2026-12-28")
        self.assertIn("headquarters", plan[0])

    def test_packet_field_override_is_category_checked(self):
        packet = fact_ops.make_packet(BANK["id"], "pilot", "headquarters")
        self.assertEqual([f["name"] for f in packet["requested_fields"]], ["headquarters"])
        with self.assertRaises(F.FactError):
            fact_ops.make_packet(BANK["id"], "pilot", "registration_number")

    def test_agent_runner_extracts_fenced_role_json(self):
        raw = "some log\n```json\n{\"role\":\"scout\",\"run_id\":\"scout-abc\"}\n```\n"
        self.assertEqual(fact_agents.extract_role_json(raw, "scout")["run_id"], "scout-abc")
        with self.assertRaises(F.FactError):
            fact_agents.extract_role_json(raw, "reviewer")

    def test_agent_runner_orchestrates_and_seals_bundle(self):
        bundle_dir = self.root / "cache" / "fact-bundles" / BANK["id"] / "run1"
        calls = []

        def fake_call(agent_cmd, agent, prompt, timeout):
            rid = re.search(r"Required run_id: (\S+)", prompt).group(1)
            calls.append((agent, rid))
            if agent == "fact-scout":
                obj = scout()
            elif agent == "fact-verifier":
                # Verifier A output must be hidden while Verifier B runs.
                if sum(1 for a, _ in calls if a == "fact-verifier") == 2:
                    self.assertFalse((bundle_dir / "verifier-a.json").exists())
                    obj = verifier("placeholder", "confirm")
                else:
                    obj = verifier("placeholder", "confirm")
            else:
                obj = review()
            obj = copy.deepcopy(obj)
            obj["run_id"] = rid
            if agent == "fact-verifier" and sum(1 for a, _ in calls if a == "fact-verifier") == 2:
                obj["run_id"] = rid
            return json.dumps(obj)

        args = SimpleNamespace(bank=BANK["id"], bundle="run1", fields="headquarters", agent_cmd="fake", timeout=10.0,
                               dry_run=False, resume=False, apply=False)
        with mock.patch.object(fact_agents, "call_agent", side_effect=fake_call):
            self.assertEqual(fact_agents.cmd_run(args), 0)
        for name in ("packet.json", "scout.json", "verifier-a.json", "verifier-b.json", "review.json"):
            self.assertTrue((bundle_dir / name).exists(), name)
        self.assertEqual([a for a, _ in calls], ["fact-scout", "fact-verifier", "fact-verifier", "fact-reviewer"])
        self.assertEqual(len({rid for _, rid in calls}), 4)

    def test_gold_scoring(self):
        run = self.root / "runs"
        bundle = run / "b1"
        for name, obj in (("scout.json", scout()), ("verifier-a.json", verifier("verify-a-001")), ("verifier-b.json", verifier("verify-b-001")), ("review.json", review())):
            F.write_json(bundle / name, obj)
        gold = {"schema": 1, "cases": [{"bank_id": BANK["id"], "expected": {"headquarters": ["Sample City, Sample State"]}, "not_found": ["md_ceo"]}]}
        result = eval_bank_facts.score(gold, run, {BANK["id"]: BANK}, SCHEMA)
        self.assertEqual(result["metrics"]["correct_accepts"], 1)
        self.assertEqual(result["metrics"]["wrong_accepts"], 0)
        self.assertEqual(result["metrics"]["precision"], 1.0)
        self.assertEqual(result["metrics"]["not_found_held"], 1)
        # An accepted field that is neither expected nor not_found is ignored.
        ignored = eval_bank_facts.score({"schema": 1, "cases": [{"bank_id": BANK["id"], "expected": {}, "not_found": ["md_ceo"]}]}, run, {BANK["id"]: BANK}, SCHEMA)
        self.assertEqual(ignored["metrics"]["accepted_total"], 0)
        self.assertEqual(ignored["metrics"]["hallucinated_accepts"], 0)


class WiringTests(unittest.TestCase):
    def test_catalog_covers_derived_file(self):
        self.assertTrue((F.ROOT / "data" / "bank-facts.json").exists())
        cat = json.loads((F.ROOT / "data" / "catalog.json").read_text())
        self.assertTrue(any(e["path"] == "bank-facts.json" for e in cat["files"]))

    def test_schema_fields_all_banks(self):
        schema = F.load_schema()
        banks = F.load_banks()
        expected = sum(1 for b in banks.values() if b.get("category") in F.categories_for(schema))
        hq = sum(1 for b in banks.values() if "headquarters" in F.applicable_fields(schema, b.get("category", "")))
        self.assertEqual(hq, expected)
        self.assertGreater(expected, 1500)


if __name__ == "__main__":
    unittest.main(verbosity=2)
