# Developer Contribution Guide

See the root [CONTRIBUTING.md](../CONTRIBUTING.md) for branch conventions, testing commands, and academic ethics guidelines.

## Running Quality Checks Locally

```bash
# Backend
cd backend
ruff check app tests
mypy app
pytest -m "not integration" --cov=app

# Frontend
cd ../frontend
npm run lint
npm run typecheck
npm test
npm run build
```
