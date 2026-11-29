"""tests/test_assignment3_memory.py — Assignment 3: Continuous Memory & Experience Engine Tests."""
import tempfile
import unittest
from pathlib import Path

from core.memory_engine import MemoryEngine
from core.orchestrator import CentralOrchestrator


class TestContinuousMemoryEngine(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.mem_dir = Path(self._tmp.name)
        self.engine = MemoryEngine(memory_dir=self.mem_dir)

    def tearDown(self):
        self._tmp.cleanup()

    def test_epistemic_classification_version_history_and_contradiction_guard(self):
        # 1. Experimentally verified fact stored
        r1 = self.engine.store_epistemic_fact(
            category="engineering",
            subject="opamp_v1",
            predicate="unity_gain_bandwidth",
            value="120 MHz",
            epistemic_status="experimentally_verified",
            source_ref="sim_run_001",
            confidence=0.98,
        )
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["action"], "created")

        # 2. Duplicate detection does not create noise
        r_dup = self.engine.store_epistemic_fact(
            category="engineering",
            subject="opamp_v1",
            predicate="unity_gain_bandwidth",
            value="120 MHz",
            epistemic_status="experimentally_verified",
        )
        self.assertEqual(r_dup["action"], "deduplicated")

        # 3. Unverified model hypothesis MUST NOT silently overwrite experimentally verified fact
        r_hyp = self.engine.store_epistemic_fact(
            category="engineering",
            subject="opamp_v1",
            predicate="unity_gain_bandwidth",
            value="80 MHz",
            epistemic_status="model_hypothesis",
            confidence=0.4,
        )
        self.assertFalse(r_hyp["ok"])
        self.assertEqual(r_hyp["action"], "contradiction_blocked")

        # 4. Verified update preserves full version history
        r_upd = self.engine.store_epistemic_fact(
            category="engineering",
            subject="opamp_v1",
            predicate="unity_gain_bandwidth",
            value="135 MHz",
            epistemic_status="experimentally_verified",
            source_ref="sim_run_002",
            confidence=0.99,
        )
        self.assertTrue(r_upd["ok"])
        self.assertEqual(r_upd["action"], "versioned_update")
        self.assertEqual(len(r_upd["fact"]["version_history"]), 1)
        self.assertEqual(r_upd["fact"]["version_history"][0]["object_value"], "120 MHz")

    def test_project_continuity_across_application_restarts(self):
        self.engine.save_project_state(
            project_id="amatya_v2",
            objective="Build autonomous kernel & 6-domain memory",
            current_state="Assignment 3 memory tests in progress",
            last_completed_actions=["Hardened autonomous_code_agent", "Built OPAV loop"],
            decisions=["Use atomic os.replace JSON + Fernet sensitive vault"],
            open_issues=["Consolidate legacy orchestrator wrapper"],
            relevant_files=["core/memory_engine.py", "core/task_orchestrator.py"],
            execution_results=[{"suite": "test_assignment2_kernel.py", "passed": 5}],
            next_recommended_operation="Run Assignment 3 full continuity suite",
        )

        # Simulate complete process restart with a fresh MemoryEngine instance
        restarted = MemoryEngine(memory_dir=self.mem_dir)
        resumed = restarted.resume_project("amatya_v2")
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed["objective"], "Build autonomous kernel & 6-domain memory")
        self.assertEqual(resumed["current_state"], "Assignment 3 memory tests in progress")
        self.assertIn("Built OPAV loop", resumed["last_completed_actions"])
        self.assertIn("core/memory_engine.py", resumed["relevant_files"])
        self.assertEqual(resumed["next_recommended_operation"], "Run Assignment 3 full continuity suite")

    def test_engineering_memory_full_10_entity_provenance_chain(self):
        pid = "ldo_regulator_1v8"
        a_proj = self.engine.record_engineering_artifact("circuit_project", pid, "v1", {"name": "1.8V LDO"})
        a_spec = self.engine.record_engineering_artifact("spec_revision", pid, "spec_r1", {"vout": 1.8, "psrr_db": -65}, [a_proj["artifact_id"]])
        a_topo = self.engine.record_engineering_artifact("topology_revision", pid, "topo_r1", {"arch": "folded_cascode"}, [a_spec["artifact_id"]])
        a_sch = self.engine.record_engineering_artifact("schematic_revision", pid, "sch_r2", {"file": "ldo_r2.sch"}, [a_topo["artifact_id"]])
        a_net = self.engine.record_engineering_artifact("netlist_revision", pid, "net_r2", {"file": "ldo_r2.spice"}, [a_sch["artifact_id"]])
        a_pdk = self.engine.record_engineering_artifact("pdk", pid, "sky130A_1.0", {"node_nm": 130}, [a_proj["artifact_id"]])
        a_simcfg = self.engine.record_engineering_artifact("simulator_config", pid, "ngspice_42_tt", {"corner": "tt", "temp_c": 27}, [a_pdk["artifact_id"]])
        a_run = self.engine.record_engineering_artifact("simulation_run", pid, "run_001", {"converged": True}, [a_net["artifact_id"], a_simcfg["artifact_id"]])
        a_test = self.engine.record_engineering_artifact("test_result", pid, "res_001", {"vout_meas": 1.798, "pass": True}, [a_run["artifact_id"]], epistemic_status="experimentally_verified")
        a_lay = self.engine.record_engineering_artifact("layout_revision", pid, "lay_r1", {"gds": "ldo_r1.gds", "drc_clean": True}, [a_sch["artifact_id"], a_test["artifact_id"]])

        # Verify across restart
        restarted = MemoryEngine(memory_dir=self.mem_dir)
        lineage = restarted.get_engineering_lineage(pid)
        self.assertEqual(lineage["count"], 10)
        self.assertIn(a_lay["artifact_id"], lineage["artifacts"])
        self.assertTrue(any(l["from"] == a_run["artifact_id"] and l["to"] == a_test["artifact_id"] for l in lineage["links"]))

    def test_procedural_search_consolidation_encryption_forgetting_and_crash_recovery(self):
        # Procedural + Working + Episodic
        self.engine.update_working_context(active_goal="Verify memory crash recovery")
        self.engine.store_procedure("Deploy FastAPI Service", ["pytest", "uvicorn main:app"], domain="devops", verified=True)
        self.engine.record_event("task_completed", "Deployed service cleanly")
        self.engine.record_event("task_completed", "Deployed service cleanly")  # duplicate

        # Consolidation deduplicates identical episodic events
        cons = self.engine.consolidate_memories()
        self.assertEqual(cons["episodic_removed"], 1)

        # Cross-domain search
        hits = self.engine.search_all_domains("FastAPI")
        self.assertTrue(any(h["domain"] == "procedural" for h in hits))

        # Encrypted sensitive record at rest (raw file must NOT expose plaintext)
        self.engine.store_sensitive_record("bank_routing", {"account_hint": "SECRET_994422"})
        raw_enc = self.engine.sensitive_path.read_text(encoding="utf-8")
        self.assertNotIn("SECRET_994422", raw_enc)
        restarted = MemoryEngine(memory_dir=self.mem_dir)
        dec = restarted.get_sensitive_record("bank_routing")
        self.assertEqual(dec["payload"]["account_hint"], "SECRET_994422")

        # Backup + simulate crash corruption + recover
        bdir = restarted.create_backup("pre_crash")
        restarted.procedural_path.write_text("{CORRUPTED_JSON", encoding="utf-8")
        corrupted = MemoryEngine(memory_dir=self.mem_dir)
        self.assertIsNone(corrupted.get_procedure("Deploy FastAPI Service"))
        rec = corrupted.recover_from_backup(bdir)
        self.assertTrue(rec["ok"])
        self.assertIsNotNone(corrupted.get_procedure("Deploy FastAPI Service"))

        # User-controlled forgetting
        fg = corrupted.forget("bank_routing", domain="sensitive")
        self.assertGreaterEqual(fg["removed"], 1)
        self.assertIsNone(corrupted.get_sensitive_record("bank_routing"))

    def test_central_orchestrator_unified_kernel_bridge(self):
        orch = CentralOrchestrator()
        self.assertTrue(callable(orch.run_autonomous_objective))
        self.assertIsNotNone(orch.get_kernel())


if __name__ == "__main__":
    unittest.main()

