from __future__ import annotations

import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from arbiter.agents import ArbiterSwarm
from arbiter.app import app
from arbiter.evals import run_benchmark_suite
from arbiter.models import ContractInput, DealStatus
from arbiter.storage import ArbiterStore


class TestArbiterSwarm(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.swarm = ArbiterSwarm(store=ArbiterStore(db_path=os.path.join(self.tmpdir.name, "t.db")))

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_compliant_deal_syncs_immediately(self) -> None:
        run = self.swarm.process_deal(
            ContractInput(
                deal_name="Clean Deal",
                counterparty="Clean Co",
                contract_text="ACV $100,000, 10% discount, Net 30, liability capped at 12 months.",
            )
        )
        self.assertEqual(run.status, DealStatus.SYNCED_TO_ERP)
        self.assertIsNotNone(run.erp_payload)
        self.assertEqual(run.erp_payload["net_acv_usd"], 90000.0)

    def test_risky_deal_pauses_and_resolves(self) -> None:
        run = self.swarm.process_deal(
            ContractInput(
                deal_name="Risky Deal",
                counterparty="Risky Co",
                contract_text="ACV $200k, twenty-five percent discount, Net 60, uncapped liability.",
            )
        )
        self.assertEqual(run.status, DealStatus.AWAITING_HITL)
        self.assertGreaterEqual(len(run.violations), 3)
        approved = self.swarm.resolve_hitl(run.run_id, approve=True, reviewer_note="CFO approved")
        self.assertEqual(approved.status, DealStatus.SYNCED_TO_ERP)

    def test_evals_pass_100_percent(self) -> None:
        report = run_benchmark_suite()
        self.assertEqual(report["total_cases"], 10)
        self.assertEqual(report["passed_cases"], 10)

    def test_api_endpoints(self) -> None:
        client = TestClient(app)
        self.assertEqual(client.get("/health").status_code, 200)
        self.assertEqual(client.get("/").status_code, 200)
        ev = client.post("/api/evals/run")
        self.assertEqual(ev.status_code, 200)
        self.assertEqual(ev.json()["pass_rate_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()
