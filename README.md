# ARBITER — Multi-Agent Deal-Desk & Contract-to-ERP Swarm

3-agent commercial governance swarm (`ClauseExtractionAgent` -> `CommercialPolicyAgent` -> `ERPSyncAgent`) with Pydantic v2 schema repair, clause-level citation grounding, margin-leakage quantification, HITL exception approval gates, and a 10-case evaluation suite.

```bash
pip install -r requirements.txt
uvicorn arbiter.app:app --reload --port 8001
python -m unittest discover -s tests -v
python -m arbiter.evals
```
