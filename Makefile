.PHONY: install dev build serve test eval

install:
	uv sync
	cd frontend && npm install

# Backend with auto-reload on :8000 and Vite dev server on :5173 (proxies /api)
dev:
	@trap 'kill 0' INT TERM; \
	uv run uvicorn app.main:app --app-dir backend --reload --port 8000 & \
	(cd frontend && npm run dev) & \
	wait

# Production-style: build the frontend once, then serve everything from :8000
build:
	cd frontend && npm run build

serve: build
	uv run uvicorn app.main:app --app-dir backend --port 8000

test:
	uv run pytest -q

eval:
	uv run python backend/tests/eval_extraction.py
