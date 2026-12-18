from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class DealStatus(str, Enum):
    SYNCED_TO_ERP = "synced_to_erp"
    AWAITING_HITL = "awaiting_hitl"
    REJECTED = "rejected"


class ContractInput(BaseModel):
    deal_name: str = Field(..., min_length=2, max_length=200)
    counterparty: str = Field(..., min_length=2, max_length=200)
    contract_text: str = Field(..., min_length=20)
    idempotency_key: Optional[str] = None


class ExtractedTerms(BaseModel):
    annual_value_usd: float = Field(..., gt=0)
    discount_pct: float = Field(..., ge=0, le=100)
    payment_terms_days: int = Field(..., ge=0, le=365)
    liability_cap_months: Optional[int] = None
    uncapped_liability: bool = False
    auto_renewal_notice_days: int = 30
    estimated_gross_margin_pct: float = 72.0
    schema_repaired_fields: List[str] = Field(default_factory=list)
    citations: Dict[str, str] = Field(default_factory=dict)


class PolicyViolation(BaseModel):
    rule_id: str
    severity: str  # HIGH | MEDIUM
    field: str
    message: str
    cited_clause: str
    margin_impact_usd: float = 0.0


class AgentSpan(BaseModel):
    agent: str
    action: str
    status: str
    latency_ms: float
    detail: Dict[str, Any] = Field(default_factory=dict)


class DealRun(BaseModel):
    run_id: str
    idempotency_key: Optional[str] = None
    deal_name: str
    counterparty: str
    status: DealStatus
    replayed_from_cache: bool = False
    extracted_terms: ExtractedTerms
    violations: List[PolicyViolation] = Field(default_factory=list)
    erp_payload: Optional[Dict[str, Any]] = None
    spans: List[AgentSpan] = Field(default_factory=list)
    total_latency_ms: float = 0.0
    reviewer_note: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class HITLDecisionRequest(BaseModel):
    reviewer_note: str = "Approved by Deal-Desk Lead"
