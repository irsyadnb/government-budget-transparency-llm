# APBD Explorer

A natural-language interface for exploring Indonesian regional government budget data (**APBD** — *Anggaran Pendapatan dan Belanja Daerah*). Users type a question in plain Indonesian, and the system returns an interactive chart with a narrative explanation.

## How It Works

A multi-stage LLM pipeline converts a free-text query into a rendered Vega-Lite visualization:

```
User query
  → Intent Normalizer (Gemini)          — parse, validate, extract time/region/constraints
  → RAG Account Retriever (ChromaDB)    — retrieve relevant APBD account codes
  → Account Selector (Gemini)           — pick the best matching accounts
  → SQL Planner (Gemini)                — generate DuckDB SQL
  → SQL Executor (DuckDB)               — run queries; auto-repair failures via LLM
  → Vega Schema Planner (rule-based + Gemini) — build Vega-Lite spec + insights
  → Frontend (Next.js + vega-embed)     — render chart
```

## Tech Stack

| Layer | Technology |
|---|---|
| Backend API | FastAPI + Uvicorn |
| Query engine | DuckDB |
| Vector store | ChromaDB |
| LLM | Google Gemini (`gemini-2.5-flash` / `gemini-2.5-flash-lite`) |
| Embeddings | Google Gemini Embedding |
| Frontend | Next.js 16, React 19, Tailwind CSS |
| Visualization | Vega / Vega-Lite / vega-embed |
| Deployment | Docker Compose |

## Project Structure

```
.
├── backend/          # FastAPI app, pipeline, warehouse, RAG
├── frontend/         # Next.js UI
├── docker-compose.yml
└── README.md
```

See [`backend/README.md`](backend/README.md) and [`frontend/README.md`](frontend/README.md) for per-service details.

## Quick Start

### With Docker Compose

```bash
cp backend/.env.example backend/.env
# Fill in GEMINI_API_KEY in backend/.env

docker compose up --build
```

- API: `http://localhost:8000`
- Frontend: `http://localhost:3000` (run separately — see frontend README)

### Without Docker (development)

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
pnpm install
pnpm dev
```

## Environment Variables

Copy `backend/.env.example` to `backend/.env` and set:

| Variable | Description |
|---|---|
| `GEMINI_API_KEY` | Google Gemini API key |
| `DUCKDB_PATH` | Path to the DuckDB database file |
| `FRONTEND_URL` | Frontend origin for CORS (default: `http://localhost:3000`) |
