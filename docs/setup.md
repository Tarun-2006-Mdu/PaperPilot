# Local & Docker Setup Guide

## Option 1: Docker Compose (Recommended)

```bash
cp .env.example .env
# Edit .env with your SECRET_KEY, POSTGRES_PASSWORD, GROQ_API_KEY, SEMANTIC_SCHOLAR_API_KEY
docker compose up --build
```

Include local Ollama:
```bash
docker compose --profile ollama up --build
```

## Option 2: Local Development

### 1. Start Infrastructure Only
```bash
docker compose up -d postgres qdrant redis
```

### 2. Backend
```bash
cd backend
python -m venv .venv
# Linux/macOS: source .venv/bin/activate | Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend
```bash
cd frontend
npm install
npm run dev
```
