# Architecture: Screenshot → Firefly III Importer ("Lazy Firefly")

## Context
The goal is to get bank transactions into an existing (remote) Firefly III instance without CSV exports. Instead, you take screenshots of your banking: online banking on desktop and banking apps on your phone, across several banks and accounts. A web app reads each screenshot with a **local OCR model** and turns the text into structured transactions with a **local LLM**. Everything runs locally on an Apple Silicon Mac (developed on a 48 GB machine). You check and correct the results in the browser, and only then are they pushed to Firefly III through its REST API.

## Key architectural decisions
| Decision | Choice | Why |
|---|---|---|
| Runtime location | **Runs natively on macOS, not in Docker** | Docker on macOS can't use the Metal GPU or Apple's Vision framework. Ollama runs natively. |
| OCR engine | **Apple Vision (via `ocrmac`)** by default, behind an `OcrEngine` interface. **PaddleOCR (PP-OCRv5, latin/German)** is the alternative | Vision runs locally on the Neural Engine. It handles German and `€` well, takes about 200 ms per image and returns line bounding boxes and confidence. The interface lets us swap in Paddle or a VLM later. |
| LLM runtime | **Ollama** (`http://localhost:11434`), using structured outputs (`format` = JSON Schema) | Runs natively with Metal acceleration. JSON-Schema-constrained decoding means the output always parses. |
| LLM model | Default **`qwen3.8:27b-mlx`** (~18 GB); any Ollama model can be selected in Settings (e.g. `qwen3:14b` for speed) | Strong at multilingual structured extraction. The MoE model is fast on Apple Silicon. Both fit in 48 GB with room left. |
| Optional VLM check | `qwen2.5vl:7b` through Ollama, used only for rows with low confidence or failed validation | A second opinion that looks at the image directly. Off by default. |
| Backend | **Python 3.12 + FastAPI**, managed with `uv` | The best ecosystem for OCR. |
| Persistence | **SQLite** via SQLModel (`data/lazy-firefly.db`); images stored in `data/uploads/` | Single user, no server to run. |
| Frontend | **React + Vite + TypeScript** (plain table, no grid library), built to static files and served by FastAPI | The review grid needs real interactivity: inline editing and row ↔ image-box highlighting. |
| Background work | In-process `asyncio` job queue, with progress sent to the browser via **SSE** | Single user, so Celery/Redis would be overkill. Processing an image takes about 5–30 s. |
| Secrets | Firefly URL + Personal Access Token in `.env` (macOS Keychain via `keyring` as an option) | |

## Processing pipeline
```
Upload (drag/drop, paste ⌘V, multi-file, images or PDFs) + pick bank profile/account (or auto-detect)
  PDFs are split into one Image per page at upload (pypdfium2, rendered at PDF_DPI)
  │
  ▼
1. Preprocess (Pillow)      – normalize to PNG, upscale small phone shots ×2, strip status bar, optional crop in UI
2. Text (OcrEngine / PDF)   – lines: text, bbox, confidence   [PDF text layer if present, else
                              Apple Vision, langs de-DE,fr-FR,it-IT,en-US]
3. Layout reconstruction    – cluster lines into visual rows by y, sort by x → "R<id>: cell | cell"
                              the LLM returns row ids, which map back to OCR line boxes
4. LLM extraction (Ollama)  – prompt = layout text + bank-profile hints + German format rules
                              output = JSON Schema: [{date_raw, amount_raw, counterparty, purpose,
                              currency, is_debit, row_ids}] + bank_name, account_iban
5. Deterministic normalize  – Python (not the LLM) parses "CHF -1'234.50", "50.–", "−1.234,56 €" → Decimal,
                              "12.11.", "Gestern", "Heute", "12. Nov" → ISO date (year inferred from
                              screenshot date / neighbouring rows); validates and flags issues
6. Enrichment               – a) counterparty → Firefly expense/revenue account (rapidfuzz + learned rules)
                              b) category/budget/tags: rules first, then LLM picks from the user's
                                 actual Firefly category list (constrained enum in the schema)
                              c) transfer detection between own accounts (IBAN/name of own assets)
7. Duplicate detection      – fetch Firefly transactions for that account ±3 days; match on
                              amount + date + fuzzy description; plus local fingerprint table
                              (handles overlapping screenshots of the same list)
8. Review UI                – user edits/approves rows
9. Push to Firefly          – POST /api/v1/transactions (withdrawal/deposit/transfer),
                              error_if_duplicate_hash=true, tag "screenshot-import" + batch tag,
                              external_id = fingerprint, notes = raw OCR text
10. Learn                   – user corrections saved as rules (counterparty pattern → dest account,
                              category, budget) and applied automatically next time
```
The LLM only does the language/layout reasoning. **Money and dates are always parsed by tested Python code.** Every extracted row keeps `source_line_ids`, so you can see in the UI exactly where each value came from.

## Bank profiles (for multiple banks/accounts)
A `BankProfile` table holds: name, matching Firefly asset account id, currency, detection keywords/IBAN fragment, optional prompt hints (e.g. "amounts in the right column; negative shown in red without minus" → hint to use a balance column or colour), and the date-format style. Primary currency is **CHF** (`DEFAULT_CURRENCY`); a profile can set EUR etc. for foreign accounts. Auto-detection checks the OCR text for keywords and IBAN. You can always override the result in the upload screen.

## Web interface (pages)
1. **Import**: drop zone / clipboard paste, profile selector, queue with live progress (SSE).
2. **Review** (the main screen): screenshot on the left with OCR boxes drawn over it, editable table on the right. Hovering a row highlights its boxes. Each row shows status chips (duplicate / low confidence / validation error / transfer) and dropdowns for account, category and budget (from Firefly). Row checkboxes, then "Push selected".
3. **History**: past batches, with per-transaction Firefly links. Undo deletes the pushed transactions through the API.
4. **Settings**: Firefly connection test, model selection (from Ollama `/api/tags`), OCR engine, bank profiles, learned rules editor.

## Project layout
```
lazy-firefly/
  pyproject.toml, .env.example, Makefile (dev / build / test)
  backend/app/
    main.py                 FastAPI app, mounts /api and serves frontend/dist
    config.py               pydantic-settings (FIREFLY_URL, FIREFLY_TOKEN, OLLAMA_URL, LLM_MODEL, OCR_ENGINE)
    api/                    routes: uploads, batches, transactions, firefly_meta, settings, events(SSE)
    pipeline/
      preprocess.py
      ocr/base.py           OcrEngine protocol + OcrLine dataclass
      ocr/apple_vision.py   ocrmac
      ocr/paddle.py         optional extra
      layout.py             row/column reconstruction
      extract.py            prompt building + Ollama structured call
      schemas.py            Pydantic models → JSON Schema for Ollama
      normalize.py          German amount/date parsing, year inference
      enrich.py             fuzzy matching, rules, LLM categorisation
      dedupe.py
      runner.py             orchestrates steps, job queue, progress events
    firefly/client.py       httpx async client: accounts, categories, budgets, tags, search, store
    db/models.py            Batch, Image, OcrLine, ExtractedTxn, BankProfile, Rule, Fingerprint
  backend/tests/
    fixtures/screenshots/*.png + *.expected.json   (golden set, your own anonymised shots)
    test_normalize.py, test_layout.py, test_dedupe.py, test_firefly_client.py (respx mocks)
    eval_extraction.py      runs the full pipeline on fixtures and reports field-level accuracy
  frontend/                 Vite + React + TS (src/pages/{Import,Review,History,Settings})
  data/                     (gitignored) sqlite db + uploads
```

## Milestones
1. **Skeleton**: uv project, FastAPI, config, Firefly client with connection test, React shell.
2. **OCR + layout**: Apple Vision engine, layout reconstruction, debug endpoint that returns boxes.
3. **Extraction**: schemas, prompt, Ollama structured call, `normalize.py` with thorough unit tests (German formats, relative dates).
4. **Review UI**: image overlay, editable grid, push to Firefly.
5. **Dedupe + enrichment + rules**.
6. **Bank profiles + auto-detection**, golden-set eval, optional VLM cross-check, PaddleOCR alternative.

## Verification
- `uv run pytest`: unit tests for normalisation (e.g. `"-1.234,56 €"`, `"1.234,56-"`, `"+ 12,00"`, `"Gestern"`, a year rollover in early January), layout clustering, dedupe and the Firefly client (mocked with respx).
- `uv run python backend/tests/eval_extraction.py`: per-field accuracy on your golden screenshots. This is the main tool for comparing models and prompts (target ≥ 98% on amount and date).
- End to end: `make dev` → open `http://localhost:8000` → upload a phone screenshot and a desktop screenshot → check rows and duplicate flags → push 1–2 rows → confirm they show up in Firefly with the `screenshot-import` tag → undo from History removes them.
- Dry-run mode (`FIREFLY_DRY_RUN=true`) logs the payloads instead of posting them, so you can test safely against your real instance.
