from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from .models import (
    AgentSpan,
    ContractInput,
    DealRun,
    DealStatus,
    ExtractedTerms,
    PolicyViolation,
)
from .storage import ArbiterStore


WORD_NUMBERS = {
    "ten": 10,
    "fifteen": 15,
    "twenty": 20,
    "twenty-five": 25,
    "thirty": 30,
    "forty-five": 45,
    "sixty": 60,
    "ninety": 90,
}

POLICY_CONFIG = {
    "max_discount_pct": 15.0,
    "max_payment_terms_days": 45,
    "min_gross_margin_pct": 60.0,
    "min_liability_cap_months": 6,
    "max_renewal_notice_days": 60,
}


class ClauseExtractionAgent:
    """Extracts structured Pydantic v2 commercial terms with deterministic schema repair."""

    @staticmethod
    def _find_sentence(text: str, keywords: List[str]) -> str:
        sentences = re.split(r"(?<=[.;\n])\s+", text.strip())
        for s in sentences:
            low = s.lower()
            if any(k in low for k in keywords):
                return s.strip()[:220]
        return "Clause inferred from full agreement context."

    def extract(self, contract_text: str) -> ExtractedTerms:
        repaired: List[str] = []
        citations: Dict[str, str] = {}

        # Annual contract value
        acv_match = re.search(r"(?:USD|\$)\s*([\d,]+(?:\.\d+)?)\s*(k|m)?", contract_text, re.IGNORECASE)
        if acv_match:
            val = float(acv_match.group(1).replace(",", ""))
            suffix = (acv_match.group(2) or "").lower()
            if suffix == "k":
                val *= 1000
                repaired.append("annual_value_usd:expanded_k_suffix")
            elif suffix == "m":
                val *= 1_000_000
                repaired.append("annual_value_usd:expanded_m_suffix")
        else:
            val = 50000.0
            repaired.append("annual_value_usd:default_fallback")
        citations["annual_value_usd"] = self._find_sentence(contract_text, ["$", "usd", "fee", "value", "acv"])

        # Discount % (numeric or word-number schema repair)
        disc_num = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:discount|off)?", contract_text, re.IGNORECASE)
        disc_word = re.search(
            r"\b(ten|fifteen|twenty|twenty-five|thirty)\s+percent\s+discount", contract_text, re.IGNORECASE
        )
        if disc_num:
            discount = float(disc_num.group(1))
        elif disc_word:
            discount = float(WORD_NUMBERS[disc_word.group(1).lower()])
            repaired.append("discount_pct:normalized_word_number")
        else:
            discount = 0.0
        citations["discount_pct"] = self._find_sentence(contract_text, ["discount", "%", "percent"])

        # Payment terms
        net_match = re.search(r"\bnet[-\s]*(\d{1,3})\b", contract_text, re.IGNORECASE)
        if net_match:
            payment_days = int(net_match.group(1))
        else:
            payment_days = 30
            repaired.append("payment_terms_days:default_net30")
        citations["payment_terms_days"] = self._find_sentence(contract_text, ["net", "payment", "invoice"])

        # Liability cap
        uncapped = bool(re.search(r"uncapped\s+liability|unlimited\s+liability", contract_text, re.IGNORECASE))
        cap_match = re.search(r"capped\s+at\s+(\d+)\s+months", contract_text, re.IGNORECASE)
        cap_months = int(cap_match.group(1)) if cap_match else (None if uncapped else 12)
        citations["liability"] = self._find_sentence(contract_text, ["liability", "indemnity", "capped"])

        # Auto-renewal notice
        notice_match = re.search(r"(\d{1,3})\s*days?\s*(?:prior\s+)?notice", contract_text, re.IGNORECASE)
        notice_days = int(notice_match.group(1)) if notice_match else 30

        # Base margin 78% minus discount impact
        gross_margin = round(max(10.0, 78.0 - discount * 0.85), 2)

        return ExtractedTerms(
            annual_value_usd=round(val, 2),
            discount_pct=round(discount, 2),
            payment_terms_days=payment_days,
            liability_cap_months=cap_months,
            uncapped_liability=uncapped,
            auto_renewal_notice_days=notice_days,
            estimated_gross_margin_pct=gross_margin,
            schema_repaired_fields=repaired,
            citations=citations,
        )


class CommercialPolicyAgent:
    """Evaluates extracted terms against deterministic deal-desk margin & legal playbooks."""

    def audit(self, terms: ExtractedTerms) -> List[PolicyViolation]:
        violations: List[PolicyViolation] = []

        if terms.discount_pct > POLICY_CONFIG["max_discount_pct"]:
            excess_pct = terms.discount_pct - POLICY_CONFIG["max_discount_pct"]
            leakage = round(terms.annual_value_usd * (excess_pct / 100.0), 2)
            violations.append(
                PolicyViolation(
                    rule_id="POL-DISC-01",
                    severity="HIGH",
                    field="discount_pct",
                    message=f"Discount {terms.discount_pct}% exceeds 15% deal-desk ceiling.",
                    cited_clause=terms.citations.get("discount_pct", ""),
                    margin_impact_usd=leakage,
                )
            )

        if terms.payment_terms_days > POLICY_CONFIG["max_payment_terms_days"]:
            violations.append(
                PolicyViolation(
                    rule_id="POL-CASH-02",
                    severity="MEDIUM",
                    field="payment_terms_days",
                    message=f"Net-{terms.payment_terms_days} payment terms exceed Net-45 policy.",
                    cited_clause=terms.citations.get("payment_terms_days", ""),
                )
            )

        if terms.uncapped_liability:
            violations.append(
                PolicyViolation(
                    rule_id="POL-LEGAL-03",
                    severity="HIGH",
                    field="uncapped_liability",
                    message="Uncapped liability clause prohibited without VP Legal sign-off.",
                    cited_clause=terms.citations.get("liability", ""),
                )
            )
        elif terms.liability_cap_months is not None and terms.liability_cap_months < POLICY_CONFIG["min_liability_cap_months"]:
            violations.append(
                PolicyViolation(
                    rule_id="POL-LEGAL-04",
                    severity="MEDIUM",
                    field="liability_cap_months",
                    message=f"Liability cap ({terms.liability_cap_months}m) below 6-month minimum.",
                    cited_clause=terms.citations.get("liability", ""),
                )
            )

        if terms.estimated_gross_margin_pct < POLICY_CONFIG["min_gross_margin_pct"]:
            violations.append(
                PolicyViolation(
                    rule_id="POL-MARG-05",
                    severity="HIGH",
                    field="estimated_gross_margin_pct",
                    message=f"Projected gross margin {terms.estimated_gross_margin_pct}% falls below 60% floor.",
                    cited_clause=terms.citations.get("discount_pct", ""),
                )
            )

        return violations


class ERPSyncAgent:
    """Generates deterministic ERP billing payload once policy checks or HITL approval succeed."""

    @staticmethod
    def build_payload(run_id: str, deal_name: str, counterparty: str, terms: ExtractedTerms) -> dict:
        net_acv = round(terms.annual_value_usd * (1.0 - terms.discount_pct / 100.0), 2)
        return {
            "erp_order_id": f"ERP-{run_id[-6:].upper()}",
            "deal_name": deal_name,
            "counterparty": counterparty,
            "gross_acv_usd": terms.annual_value_usd,
            "discount_pct": terms.discount_pct,
            "net_acv_usd": net_acv,
            "payment_terms": f"NET_{terms.payment_terms_days}",
            "billing_frequency": "ANNUAL_IN_ADVANCE",
            "synced_at": datetime.now(timezone.utc).isoformat(),
        }


class ArbiterSwarm:
    """Coordinates Extraction -> Commercial Policy Guardrail -> ERP Sync with HITL gating."""

    def __init__(self, store: Optional[ArbiterStore] = None) -> None:
        self.store = store or ArbiterStore()
        self.extractor = ClauseExtractionAgent()
        self.auditor = CommercialPolicyAgent()
        self.erp = ERPSyncAgent()

    def process_deal(self, inp: ContractInput) -> DealRun:
        if inp.idempotency_key:
            cached = self.store.get_by_idempotency(inp.idempotency_key)
            if cached:
                cached.replayed_from_cache = True
                return cached

        t0 = time.perf_counter()
        run_id = f"deal_{uuid.uuid4().hex[:10]}"
        spans: List[AgentSpan] = []

        # Agent 1: Clause Extraction + Schema Repair
        e0 = time.perf_counter()
        terms = self.extractor.extract(inp.contract_text)
        spans.append(
            AgentSpan(
                agent="ClauseExtractionAgent",
                action="extract_pydantic_terms",
                status="ok",
                latency_ms=round((time.perf_counter() - e0) * 1000, 3),
                detail={"repaired_fields": terms.schema_repaired_fields},
            )
        )

        # Agent 2: Policy & Margin Guardrail
        p0 = time.perf_counter()
        violations = self.auditor.audit(terms)
        spans.append(
            AgentSpan(
                agent="CommercialPolicyAgent",
                action="audit_playbook_rules",
                status="flagged" if violations else "passed",
                latency_ms=round((time.perf_counter() - p0) * 1000, 3),
                detail={"violation_count": len(violations), "rules": [v.rule_id for v in violations]},
            )
        )

        # Agent 3: ERP Sync or HITL Gate
        s0 = time.perf_counter()
        if violations:
            status = DealStatus.AWAITING_HITL
            erp_payload = None
            spans.append(
                AgentSpan(
                    agent="ERPSyncAgent",
                    action="hitl_exception_gate",
                    status="paused_for_approval",
                    latency_ms=round((time.perf_counter() - s0) * 1000, 3),
                    detail={"requires_approval_for": [v.rule_id for v in violations]},
                )
            )
        else:
            status = DealStatus.SYNCED_TO_ERP
            erp_payload = self.erp.build_payload(run_id, inp.deal_name, inp.counterparty, terms)
            self.store.record_erp_order(
                erp_payload["erp_order_id"],
                run_id,
                inp.counterparty,
                erp_payload["net_acv_usd"],
                erp_payload["synced_at"],
            )
            spans.append(
                AgentSpan(
                    agent="ERPSyncAgent",
                    action="commit_erp_order",
                    status="synced",
                    latency_ms=round((time.perf_counter() - s0) * 1000, 3),
                    detail={"erp_order_id": erp_payload["erp_order_id"]},
                )
            )

        run = DealRun(
            run_id=run_id,
            idempotency_key=inp.idempotency_key,
            deal_name=inp.deal_name,
            counterparty=inp.counterparty,
            status=status,
            extracted_terms=terms,
            violations=violations,
            erp_payload=erp_payload,
            spans=spans,
            total_latency_ms=round((time.perf_counter() - t0) * 1000, 3),
        )
        self.store.save_run(run)
        return run

    def resolve_hitl(self, run_id: str, approve: bool, reviewer_note: str) -> Optional[DealRun]:
        run = self.store.get_run(run_id)
        if not run:
            return None
        if run.status != DealStatus.AWAITING_HITL:
            return run

        t0 = time.perf_counter()
        run.reviewer_note = reviewer_note
        if approve:
            payload = self.erp.build_payload(run.run_id, run.deal_name, run.counterparty, run.extracted_terms)
            self.store.record_erp_order(
                payload["erp_order_id"],
                run.run_id,
                run.counterparty,
                payload["net_acv_usd"],
                payload["synced_at"],
            )
            run.erp_payload = payload
            run.status = DealStatus.SYNCED_TO_ERP
            run.spans.append(
                AgentSpan(
                    agent="ERPSyncAgent",
                    action="hitl_approved_sync",
                    status="synced",
                    latency_ms=round((time.perf_counter() - t0) * 1000, 3),
                    detail={"erp_order_id": payload["erp_order_id"], "note": reviewer_note},
                )
            )
        else:
            run.status = DealStatus.REJECTED
            run.spans.append(
                AgentSpan(
                    agent="ERPSyncAgent",
                    action="hitl_rejected",
                    status="rejected",
                    latency_ms=round((time.perf_counter() - t0) * 1000, 3),
                    detail={"note": reviewer_note},
                )
            )

        self.store.save_run(run)
        return run
