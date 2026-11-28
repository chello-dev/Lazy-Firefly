# Lazy Firefly

Import bank transactions into [Firefly III](https://www.firefly-iii.org/) from screenshots and PDF statements. Text recognition (OCR) and the LLM both run locally on your Mac, and you review everything in a web UI before it is sent to Firefly.

```
screenshot → Apple Vision OCR → row layout → local LLM (Ollama) → Swiss/German amount/date parsing
          → account/category matching, rules, duplicate check → review in browser → Firefly III API
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design.

## Requirements

- macOS on Apple Silicon (Apple Vision OCR; 32 GB+ RAM recommended for the default model)
- [Ollama](https://ollama.com) with a model pulled, e.g. `ollama pull qwen3:14b` (default: `qwen3.8:27b-mlx`)
- [uv](https://docs.astral.sh/uv/) and Node 20+
- A Firefly III instance and a **Personal Access Token** (Firefly → Options → Profile → OAuth → Personal Access Tokens)

## Setup

```sh
make install
cp .env.example .env        # set FIREFLY_URL and FIREFLY_TOKEN; keep FIREFLY_DRY_RUN=true for a first test
make serve                  # builds the frontend, serves everything on http://localhost:8000
```

For development, `make dev` runs the API with auto-reload on :8000 and Vite on http://localhost:5173.

## Usage

1. **Settings**: test the Firefly connection, pick models, and add a **bank profile** for each bank. A profile links the bank's screenshots to a Firefly asset account, and keywords or an IBAN fragment found in the screenshot select it automatically.
2. **Import**: drop, choose or paste (⌘V) screenshots of a transaction list, or **PDF statements**. A PDF is split into one review tab per page. If the PDF has a text layer (normal e-statements), the exact text is used and no OCR is needed. Scanned PDFs go through OCR.
3. **Review**: hover a row to see where it was read from in the screenshot. Zoom the screenshot with − / + or ⌘ + scroll (trackpad pinch works too), or open it full-window with **⤢ Enlarge** or a double-click (Esc closes, ← / → switch images). Fix dates, amounts, accounts, categories and budgets. Rows that are already in Firefly, or appear twice across overlapping screenshots, are unticked automatically.
   **One by one** (button in the batch header, or "check" on any row) shows a single row with a large crop of exactly the part of the screenshot/PDF it was read from, plus a mini-map of the page. Keys: **↵** confirm & next · **S** skip · **← / →** previous/next · **C** more context. Filter to "not yet reviewed" or "needs attention"; progress is saved, so you can stop and resume.
4. **Push**: creates the transactions in Firefly, tagged `screenshot-import` and `import-batch-<n>`. You can undo per row or per batch (from History).

When you correct an account, category or budget, the change is saved as a **rule** for that counterparty and applied on future imports. You can edit rules under Settings.

## Options (`.env`)

| Variable | Default | |
|---|---|---|
| `FIREFLY_DRY_RUN` | `false` | Log payloads instead of creating transactions |
| `PDF_DPI` / `PDF_MAX_PAGES` | `200` / `30` | Page render resolution and page limit for PDFs |
| `DEFAULT_CURRENCY` | `CHF` | Currency used unless a bank profile sets another or the screenshot prints an ISO code |
| `LLM_MODEL` | `qwen3.8:27b-mlx` | Any Ollama model; also selectable in Settings |
| `LLM_KEEP_ALIVE` | `30m` | How long Ollama keeps the model loaded; avoids slow cold starts between steps |
| `OCR_ENGINE` | `apple_vision` | `paddle` needs `uv sync --extra paddle` |
| `VLM_CROSSCHECK` / `VLM_MODEL` | `false` / `qwen2.5vl:7b` | Re-read unclear rows with a vision model |

## Tests and accuracy

```sh
make test   # unit + API tests (Firefly mocked)
make eval   # OCR + LLM on backend/tests/fixtures/screenshots, prints per-field accuracy
```

To measure accuracy on your own banks, add anonymised screenshots or PDFs to `backend/tests/fixtures/screenshots/` together with a `<name>.expected.json` (see the existing examples). Then run `make eval` with different `--model` values to compare.

## License

[MIT](LICENSE)
