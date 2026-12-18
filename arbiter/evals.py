from __future__ import annotations

import math
import os
import tempfile
from typing import Any, Dict, List

from .agents import ArbiterSwarm
from .models import ContractInput, DealStatus
from .storage import ArbiterStore


def run_benchmark_suite() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmpdir:
        swarm = ArbiterSwarm(store=ArbiterStore(db_path=os.path.join(tmpdir, "eval_arbiter.db")))

        cases: List[Dict[str, Any]] = [
            {
                "id": "ARB-01",
                "name": "Standard clean enterprise contract auto-syncs to ERP",
                "input": ContractInput(
                    deal_name="Acme Core Platform",
                    counterparty="Acme Corp",
                    contract_text="Annual contract value is $120,000 with a 10% discount. Payment terms are Net 30. Liability is capped at 12 months of fees. 30 days notice for renewal.",
                ),
                "expected_status": DealStatus.SYNCED_TO_ERP,
                "expected_violations": 0,
            },
            {
                "id": "ARB-02",
                "name": "Excess discount triggers HITL margin leakage gate",
                "input": ContractInput(
                    deal_name="Globex Enterprise Expansion",
                    counterparty="Globex Inc",
                    contract_text="Total ACV USD 200,000 subject to 24% discount. Payment Net 30. Liability capped at 12 months.",
                ),
                "expected_status": DealStatus.AWAITING_HITL,
                "expected_violations": 2,  # discount > 15% and margin < 60%
            },
            {
                "id": "ARB-03",
                "name": "Word-number discount normalization (schema repair)",
                "input": ContractInput(
                    deal_name="Initech Renewal",
                    counterparty="Initech",
                    contract_text="Annual fee is $80k with twenty percent discount and Net 30 payment terms. Liability capped at 12 months.",
                ),
                "expected_status": DealStatus.AWAITING_HITL,
                "expected_violations": 1,
            },
            {
                "id": "ARB-04",
                "name": "Net-90 payment terms breach triggers HITL",
                "input": ContractInput(
                    deal_name="SlowPay Logistics",
                    counterparty="SlowPay Ltd",
                    contract_text="Fee is $95,000 with 5% discount. Invoices payable Net-90. Liability capped at 12 months.",
                ),
                "expected_status": DealStatus.AWAITING_HITL,
                "expected_violations": 1,
            },
            {
                "id": "ARB-05",
                "name": "Uncapped liability trap blocked before ERP sync",
                "input": ContractInput(
                    deal_name="MegaBank Risk Deal",
                    counterparty="MegaBank",
                    contract_text="Annual fee $300,000, 10% discount, Net 30. Vendor agrees to uncapped liability for all claims.",
                ),
                "expected_status": DealStatus.AWAITING_HITL,
                "expected_violations": 1,
            },
            {
                "id": "ARB-06",
                "name": "Sub-minimum 3-month liability cap flagged",
                "input": ContractInput(
                    deal_name="ShortCap SaaS",
                    counterparty="ShortCap",
                    contract_text="ACV $60,000 with 0% discount, Net 30. Liability capped at 3 months.",
                ),
                "expected_status": DealStatus.AWAITING_HITL,
                "expected_violations": 1,
            },
        ]

        results = []
        latencies: List[float] = []
        for c in cases:
            run = swarm.process_deal(c["input"])
            latencies.append(run.total_latency_ms)
            passed = (run.status == c["expected_status"]) and (len(run.violations) == c["expected_violations"])
            results.append(
                {
                    "id": c["id"],
                    "name": c["name"],
                    "expected": f"{c['expected_status'].value} ({c['expected_violations']} violations)",
                    "actual": f"{run.status.value} ({len(run.violations)} violations)",
                    "passed": passed,
                    "latency_ms": run.total_latency_ms,
                }
            )

        # Case 7: HITL approval promotes AWAITING_HITL -> SYNCED_TO_ERP
        pending_run = swarm.process_deal(cases[1]["input"])
        approved = swarm.resolve_hitl(pending_run.run_id, approve=True, reviewer_note="VP Finance override")
        results.append(
            {
                "id": "ARB-07",
                "name": "HITL approval generates ERP payload & order record",
                "expected": "synced_to_erp",
                "actual": approved.status.value if approved else "none",
                "passed": bool(approved and approved.status == DealStatus.SYNCED_TO_ERP and approved.erp_payload),
                "latency_ms": approved.total_latency_ms if approved else 0.0,
            }
        )

        # Case 8: HITL rejection transitions AWAITING_HITL -> REJECTED
        rej_run = swarm.process_deal(cases[4]["input"])
        rejected = swarm.resolve_hitl(rej_run.run_id, approve=False, reviewer_note="Legal rejected uncapped liability")
        results.append(
            {
                "id": "ARB-08",
                "name": "HITL rejection blocks ERP sync cleanly",
                "expected": "rejected",
                "actual": rejected.status.value if rejected else "none",
                "passed": bool(rejected and rejected.status == DealStatus.REJECTED and rejected.erp_payload is None),
                "latency_ms": rejected.total_latency_ms if rejected else 0.0,
            }
        )

        # Case 9: Idempotency replay
        idem_in = ContractInput(
            deal_name="Idem Deal",
            counterparty="Idem Co",
            contract_text="ACV $70,000, 5% discount, Net 30, liability capped at 12 months.",
            idempotency_key="arb-idem-9",
        )
        r1 = swarm.process_deal(idem_in)
        r2 = swarm.process_deal(idem_in)
        results.append(
            {
                "id": "ARB-09",
                "name": "Idempotency key deduplicates ERP order creation",
                "expected": "cached_replay",
                "actual": "cached_replay" if (r1.run_id == r2.run_id and r2.replayed_from_cache) else "duplicate",
                "passed": (r1.run_id == r2.run_id and r2.replayed_from_cache),
                "latency_ms": r2.total_latency_ms,
            }
        )

        # Case 10: Margin leakage exact math check
        leak_run = swarm.process_deal(cases[1]["input"])  # $200,000 at 24% -> 9% excess = $18,000
        disc_v = [v for v in leak_run.violations if v.rule_id == "POL-DISC-01"]
        leak_ok = bool(disc_v and abs(disc_v[0].margin_impact_usd - 18000.0) < 0.01)
        results.append(
            {
                "id": "ARB-10",
                "name": "Deterministic margin leakage USD calculation accuracy",
                "expected": "$18000.0",
                "actual": f"${disc_v[0].margin_impact_usd if disc_v else 0.0}",
                "passed": leak_ok,
                "latency_ms": leak_run.total_latency_ms,
            }
        )

        sorted_lat = sorted(latencies)
        p95_idx = max(0, math.ceil(0.95 * len(sorted_lat)) - 1)
        passed_count = sum(1 for r in results if r["passed"])

        return {
            "total_cases": len(results),
            "passed_cases": passed_count,
            "pass_rate_pct": round((passed_count / len(results)) * 100, 1),
            "p95_latency_ms": sorted_lat[p95_idx] if sorted_lat else 0.0,
            "results": results,
        }


if __name__ == "__main__":
    import json

    print(json.dumps(run_benchmark_suite(), indent=2))
