# ARBITER — Multi-Agent Contract Governance, Deal-Desk & ERP Execution Swarm

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-09090b?style=flat&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Microservice-09090b?style=flat&logo=fastapi&logoColor=38bdf8)](https://fastapi.tiangolo.com/)
[![Evals](https://img.shields.io/badge/Eval_Accuracy-10%2F10_(100%25)-10b981?style=flat)](#verified-benchmark-results)
[![Margin Guard](https://img.shields.io/badge/Margin_Leakage_Check-%2418%2C000_Verified-38bdf8?style=flat)](#how-it-works-under-the-hood)

> **A 3-agent commercial deal-desk swarm that extracts unstructured enterprise contract terms into Pydantic v2 schemas with deterministic repair, audits margin and legal policy rules with clause citations, and gates risky ERP orders behind asynchronous Human-in-the-Loop (HITL) approvals.**

**Live Portfolio:** [`qusaitailor992006.github.io/qusai-portfolio`](https://qusaitailor992006.github.io/qusai-portfolio/) · **Author:** Qusai Mustafa Tailor ([LinkedIn](https://www.linkedin.com/in/qusai-tailor))

---

## The Problem ARBITER Solves

Sales and procurement teams frequently push custom PDF/text agreements straight toward billing with hidden margin leaks and legal exposure:
- Discounts formatted inconsistently (`"twenty-five percent"` vs `"25%"` or `"$180k"` vs `"USD 180,000"`).
- Non-standard payment terms (`Net 60`, `Net 90`) hurting cash conversion.
- Uncapped indemnity or sub-6-month liability caps slipping past finance review into automated ERP invoicing.

**ARBITER** eliminates manual deal-desk bottlenecks without letting probabilistic extraction commit unverified commercial terms.

---

## System Architecture

```mermaid
flowchart LR
    In["ContractInput (deal_name, counterparty, contract_text, idempotency_key)"] --> API["FastAPI Deal-Desk API"]
    API --> Idem{"Idempotency Cache Hit?"}
    Idem -- Yes --> Cached["Return Cached DealRun"]
    Idem -- No --> A1["1. ClauseExtractionAgent (Pydantic v2 + Schema Repair + Sentence Citations)"]
    A1 --> A2["2. CommercialPolicyAgent (Discount / Net-45 / Liability / Margin Playbook)"]
    A2 --> Gate{"Policy Violations > 0?"}
    Gate -- No --> A3["3. ERPSyncAgent -> SYNCED_TO_ERP + SQLite erp_orders"]
    Gate -- Yes --> HITL["AWAITING_HITL (Exception Queue + Margin Impact USD)"]
    HITL -- "POST /api/deals/{id}/approve" --> A3
    HITL -- "POST /api/deals/{id}/reject" --> Rej["DealStatus.REJECTED (Zero ERP Mutation)"]
```

---

## How It Works Under the Hood

### 1. `ClauseExtractionAgent` with Deterministic Schema Repair (`arbiter/agents.py`)
- Parses `annual_value_usd`, `discount_pct`, `payment_terms_days`, `liability_cap_months`, `uncapped_liability`, `auto_renewal_notice_days`, and `estimated_gross_margin_pct` into strict **Pydantic v2** `ExtractedTerms`.
- Automatically repairs common real-world formatting anomalies and logs every repair in `schema_repaired_fields`:
  - Expands shorthand currency suffixes (`$80k` → `80000.0`, `$1.5m` → `1500000.0`).
  - Normalizes spelled-out discount words (`"twenty-five percent discount"` → `25.0`).
  - Falls back safely on missing payment terms (`default_net30`).
- Captures exact source sentences in `citations` so reviewers can verify every extracted number against the original contract clause.

### 2. `CommercialPolicyAgent` Deterministic Guardrail Playbook
Evaluates extracted terms against explicit corporate thresholds (`POLICY_CONFIG`):
- **`POL-DISC-01` (Discount Ceiling `15%`):** Flags excess discounts and computes exact dollar margin leakage (`annual_value_usd * (excess_pct / 100)`).
- **`POL-CASH-02` (Payment Terms `Net-45` max):** Flags extended cash terms (`Net 60`, `Net 90`).
- **`POL-LEGAL-03` / `POL-LEGAL-04` (Liability Guardrails):** Blocks uncapped liability clauses and sub-6-month liability caps.
- **`POL-MARG-05` (Gross Margin Floor `60%`):** Blocks deals whose post-discount margin drops below floor.

### 3. `ERPSyncAgent`, Idempotency & HITL Persistence (`arbiter/storage.py`)
- Compliant contracts auto-commit deterministic `ERPPayload` schedules (`erp_order_id`, `gross_acv_usd`, `discount_pct`, `net_acv_usd`, `payment_terms`, `ANNUAL_IN_ADVANCE`) into `erp_orders` in **SQLite WAL**.
- Non-compliant contracts pause at `DealStatus.AWAITING_HITL` until an operator approves (`/approve`) or rejects (`/reject`) via API or dashboard.
- Duplicate submissions sharing an `idempotency_key` return the cached `DealRun` without creating duplicate ERP orders.

---

## Verified Benchmark Results

Running `python -m arbiter.evals` validates 10 end-to-end commercial scenarios in an isolated SQLite WAL database:

| Metric | Measured Result |
| :--- | :--- |
| **Unit & FastAPI Integration Tests (`tests/test_arbiter.py`)** | **4 / 4 passed** (`0.461s`) |
| **Deal-Desk Evaluation Suite (`arbiter/evals.py`)** | **10 / 10 passed (100.0%)** |
| **Margin Leakage Calculation Verification (`ARB-10`)** | **$18,000.00** exact match (`$200k` at `24%` vs `15%` cap) |
| **P95 Processing Latency** | **9.294 ms** |

<details>
<summary>Inspect all 10 verified evaluation cases</summary>

- `ARB-01`: Standard clean enterprise contract auto-syncs to ERP (`synced_to_erp`, 0 violations, `9.294 ms`)
- `ARB-02`: Excess discount (`24%`) triggers HITL margin leakage gate (`awaiting_hitl`, 2 violations, `0.260 ms`)
- `ARB-03`: Word-number discount normalization (`"twenty percent"`) schema repair (`awaiting_hitl`, 1 violation, `0.198 ms`)
- `ARB-04`: `Net-90` payment terms breach triggers HITL (`awaiting_hitl`, 1 violation, `0.231 ms`)
- `ARB-05`: Uncapped liability trap blocked before ERP sync (`awaiting_hitl`, 1 violation, `0.210 ms`)
- `ARB-06`: Sub-minimum 3-month liability cap flagged (`awaiting_hitl`, 1 violation, `0.188 ms`)
- `ARB-07`: HITL approval promotes `AWAITING_HITL` → `SYNCED_TO_ERP` with ERP order record (`0.235 ms`)
- `ARB-08`: HITL rejection blocks ERP sync cleanly (`rejected`, `0.243 ms`)
- `ARB-09`: Idempotency key deduplicates ERP order creation (`cached_replay`, `7.576 ms`)
- `ARB-10`: Deterministic margin leakage USD accuracy (`$18000.0`, `0.239 ms`)

</details>

---

## Project Structure

```text
arbiter-deal-desk/
├── arbiter/
│   ├── app.py              # FastAPI Deal-Desk API & dashboard server
│   ├── agents.py           # ClauseExtractionAgent, CommercialPolicyAgent, ERPSyncAgent, ArbiterSwarm
│   ├── evals.py            # 10-case reproducible deal-desk evaluation suite
│   ├── models.py           # Pydantic v2 contract, policy violation & span schemas
│   ├── storage.py          # SQLite WAL persistence (deal_runs, erp_orders)
│   └── static/index.html   # Interactive Deal-Desk Governance Dashboard
├── tests/
│   └── test_arbiter.py     # Unit + FastAPI TestClient integration suite (4 tests)
├── Dockerfile
└── requirements.txt
```

---

## Quickstart & Verification

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run automated unit & API integration tests
python -m unittest discover -s tests -v

# 3. Run the 10-case evaluation suite
python -m arbiter.evals

# 4. Launch the Deal-Desk Dashboard & API
uvicorn arbiter.app:app --reload --port 8001
```

Open **`http://localhost:8001`** for the interactive UI or **`http://localhost:8001/docs`** for OpenAPI Swagger docs.
