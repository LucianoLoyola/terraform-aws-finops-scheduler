## Summary

<!-- What does this PR change, and why? One or two sentences. -->

## Type of change

- [ ] Bug fix
- [ ] New feature
- [ ] Breaking change
- [ ] Documentation
- [ ] Infrastructure / CI

## Checklist

- [ ] I read [CONTRIBUTING.md](../docs/CONTRIBUTING.md)
- [ ] `terraform fmt -check` / `terraform validate` / `tflint` pass locally (if `.tf` files changed)
- [ ] Backend tests pass locally (`cd backend && pytest -q -n auto`) (if backend code changed)
- [ ] Frontend tests pass locally (`cd frontend && npm test`) (if frontend code changed)
- [ ] I updated relevant docs (README, runbook, variables) if behavior/inputs changed
- [ ] Commits follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, etc.) — required for automated release versioning

## Related issues

<!-- Closes #123 -->

## How was this tested?

<!-- Local run, moto-mocked tests, real AWS account test, etc. -->
