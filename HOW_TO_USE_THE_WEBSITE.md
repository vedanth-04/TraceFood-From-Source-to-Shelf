# HOW TO USE THE WEBSITE

This guide covers running TraceFood on Windows and using its eight sections. If this laptop already has TraceFood configured, skip first-time setup and use **Start the website**.

## 1. First-time setup

Install Python 3.12, Node.js 24 with npm, Git, and Docker Desktop with its Linux engine running. The project was checked with Python 3.12.5, Node 24.16.0 and npm 11.13.0. PostgreSQL 17 runs in Docker; a separate PostgreSQL installation is unnecessary.

Clone the repository and open PowerShell in its root folder:

```powershell
git clone https://github.com/vedanth-04/TraceFood-From-Source-to-Shelf.git
Set-Location TraceFood-From-Source-to-Shelf
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.lock
.\.venv\Scripts\python.exe scripts\setup_local.py
docker compose up -d --wait db
```

Run each command successfully before continuing. The setup script creates random credentials in an ignored `.env`, without printing them. It refuses to overwrite an existing configuration. Keep that file private. `.env.example` lists the settings; do not replace real settings with its blank values.

Create the dedicated demonstration database and generate its fictional records once:

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m app.seed prepare --database tracefood_commercial
..\.venv\Scripts\python.exe -m app.seed generate --database tracefood_commercial
..\.venv\Scripts\python.exe -m app.seed coverage --database tracefood_commercial
..\.venv\Scripts\python.exe -m app.seed audit --database tracefood_commercial
Pop-Location
.\.venv\Scripts\python.exe scripts\select_demo.py
Push-Location frontend
npm.cmd ci
Pop-Location
```

Generation can take a while and refuses a nonempty target. It is **not** part of normal startup. The default history covers 28 November 2025 through 28 November 2026; stock eligibility uses the actual current date, so historical fresh batches may have expired. The generator accepts explicit `--start YYYY-MM-DD` and `--end YYYY-MM-DD` for another past period. Preserve the associated local generation metadata when using the model pipeline.

The GitHub repository contains no pre-generated database, model binary or dataset export. Generation writes those local outputs under ignored `artifacts/` paths. Do not reset an existing database to repeat setup.

## 2. Start the website

From the repository root, start Docker Desktop and run:

```powershell
docker compose up -d db
```

In an API terminal opened at the repository root:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

In a second terminal opened at the repository root:

```powershell
Set-Location frontend
npm.cmd run dev
```

Open **http://127.0.0.1:5173**. Leave both terminals running while using the app. Stop them with Ctrl+C. `docker compose stop db` stops the database while retaining its volume. Do not use `docker compose down -v` for ordinary shutdown.

To use broader English queries, start your installed Ollama app, or run `ollama serve` if it is not already running. Use `ollama list` to find an installed model. Set these values in your private root `.env` and restart the API:

```dotenv
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_MODEL=llama3.1:8b
LLM_API_KEY=
```

Use a model you actually have installed. Without a running model, choose **Built-in examples (limited)** in AI Assistant. The rest of the website does not require Ollama.

## 3. Find records

The left sidebar always shows the eight sections. Use the top search box, or Ctrl+K, to find participants, products, batches, transactions and locations. Use arrow keys and Enter to open a search result; Escape closes search. Linked IDs connect batches, businesses, production records and transactions. Filters and page numbers remain in the URL where supported.

### Overview

See database counts, recent batches and recent comparable market prices. Open a batch or a registration shortcut to continue. Stock status does not certify food safety.

### Farms, Factories & Warehouses, Retailers

Search and filter the directories, then open a business. Its page shows recorded products, stock, connected parties and history. Factories can manufacture; warehouse-only facilities cannot. Retailer offer entry records a listing price separately from a transfer. Contextual links preselect records for registration or AI questions.

### Batch Explorer

Filter batches and open one to see its own flowchart. Two batches of the same product have separate charts.

- **Downstream** follows that batch's journey and destinations.
- **Upstream** shows recorded material ancestors.
- **Complete** combines its upstream and downstream paths without expanding sideways into sibling batches through shared ingredients.

Use zoom, pan, Fit to view and Fullscreen to inspect a chart. Select an edge for quantities, amounts and its underlying record. Select a node's Details & actions for stock and related records. Explicit expansion controls reveal additional recorded paths when a chart is bounded.

**Simulate defect** calculates a hypothetical downstream impact without saving a report. Reset clears the simulation. **Report defect** saves only after confirmation; resolution closes the active warning while preserving report history. A concern at one batch/location does not mark unrelated products or move backward to suppliers.

### Registration

Choose an operation, enter the required fields, review the calculated details, then confirm:

1. **Participant:** select farm, facility or retailer and enter business/location details.
2. **Raw batch:** select the producing farm and raw product, quantity, production time and expiry.
3. **Manufacturing:** select a factory, a seeded recipe, eligible raw-input batches, output quantity and dates. One confirmed operation creates the finished batch and consumes inputs atomically.
4. **Transaction:** select source, destination, batch, quantity, price per canonical unit and time. Review the exact calculated amount before saving.

Supported routes are farm → facility, farm → retailer and facility → retailer. The database rejects insufficient/expired stock, incompatible units, invalid routes and chronology violations. Use the success links to inspect the saved record and updated inventory. Times display in India Standard Time; monetary values use INR.

### Market

Choose a product and filter dates, location, stage or unit. Transaction averages are quantity-weighted; retailer listing averages are separate. Offers have no trade volume. Compare the same product/unit, inspect the price history and stage tables, and expand underlying records. **Export filtered CSV** downloads the selected records. Gaps mean no recorded observations, not a zero price.

Model observations link to their exact source record and historical comparison. No evaluated model artifacts appear on a fresh clone until you generate them locally.

### AI Assistant

Type a question and press **Send request**. Examples:

- How many farms are there?
- How many farms are registered in Mysuru?
- Count farms by city
- How many tomatoes were sold in last 3 months?
- Show stock for Tomato Ketchup
- Where did B4 originate?

Answers show actual database results. Expand **View executed SQL** to inspect SQL and bound parameters. Counts and stock filters use exact catalog cities/products; unknown or ambiguous scopes may need clarification. “Sold” refers to recorded transfers, with stages kept separate, because end-consumer sales are not recorded.

For voice, use a supported browser such as Chrome/Edge, click **Voice to text**, allow microphone access and speak. Review/edit the transcript before sending. Browser recognition may use an online service even when Ollama runs locally. If recognition is unavailable or permission is denied, type the request.

For a transfer, try **Transfer 100 kg ketchup from this factory to this shop**. This opens an editable draft. Select exact participants and an eligible batch, then supply the unit and price. “This factory/shop” needs verified context or an explicit selection. Weight converts to bottles/packets only when the product declares a net weight, and indivisible units must be whole. Review the source, destination, canonical quantity, unit price and amount before clicking **Confirm and record transfer**. Only confirmation writes; the receipt links to updated inventory and history. Generated SQL itself cannot write. Check history before preparing another independent request after an uncertain/expired confirmation.

## 4. Optional local anomaly models

After generating, auditing and selecting the demonstration database, run from `backend`:

```powershell
..\.venv\Scripts\python.exe -m app.ml --metadata ../artifacts/m2/tracefood_commercial/generation.json --output ../artifacts/m5/tracefood_commercial --persist-alerts
```

This trains/evaluates chronological price/yield models and persists source-linked observations. Its generated evaluation files and model binaries remain local and ignored. Scores are unusualness, not a fraud diagnosis. Missing comparable history can produce abstention.

## 5. Developer checks

Create the isolated test database once, from `backend`:

```powershell
..\.venv\Scripts\python.exe -m app.db.bootstrap --phase roles --database tracefood_test
..\.venv\Scripts\python.exe -m app.db.migrate_test
..\.venv\Scripts\python.exe -m app.db.bootstrap --phase grants --database tracefood_test
..\.venv\Scripts\python.exe -m pytest -q --tb=short
```

Then stop any normal Vite process and run from `frontend`:

```powershell
npm.cmd run build
npx.cmd playwright install chromium
npm.cmd test
```

Backend and browser tests share `tracefood_test`, so run the suites sequentially. Browser tests manage ports 8002/5174 and write isolated fixtures only to the test database.

## 6. Common problems

- **Website cannot load:** keep API and Vite running; confirm Docker PostgreSQL is healthy and ports 8000/5173 are free.
- **Empty database:** complete the one-time generation and selection steps, then restart the API.
- **Provider unavailable:** start Ollama/check its installed model and `.env`, or select limited built-in mode.
- **No eligible stock:** use a batch still held by that source and not expired. Historical ledger stock can remain visible after expiry.
- **Transfer rejected:** inspect the validation message, source stock, route, units and event time; no partial transfer should remain.
- **Old checkout/database:** apply incremental migrations from `backend` using `..\.venv\Scripts\python.exe -m alembic upgrade head`; restart the API. Do not repeat generation or reset the volume.
