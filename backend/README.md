# AWS-FinOps-Scheduler backend

Python + boto3 code for the single `Compute_Lambda` that plays three roles:

1. **REST API** under `/api/*` (rules CRUD, manual actions, history, auth).
2. **Static host** for the React SPA (`static/`), with SPA-route fallback to `index.html`.
3. **Scheduled executor** invoked by EventBridge Scheduler with a
   `{"source":"scheduler","rule_id":...}` payload.

## Layered architecture

The dependency direction is strictly downward:

```
handler.py  ->  router.py  ->  {domain, services}  ->  repositories
```

- `handler.py` — Lambda entrypoint. Classifies each invocation as HTTP vs
  scheduler vs unknown and delegates. No business logic here.
- `router.py` — REST route table, SPA fallback seam, auth-middleware seam,
  error masking.
- `domain/` — pure logic (no AWS calls): rule validation, cron translation, TTL.
- `services/` — AWS I/O for EC2 and EventBridge Scheduler.
- `repositories/` — DynamoDB persistence.

This task (Task 1) only establishes the skeleton: dispatch, the route table with
`GET /api/health`, the pass-through auth-middleware seam, and the pytest harness.
Domain/services/repositories are implemented in later tasks.

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

Property-based tests use Hypothesis with a default of `max_examples=100`
(configured in `tests/conftest.py`).
