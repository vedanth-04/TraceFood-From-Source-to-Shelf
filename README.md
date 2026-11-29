# TraceFood — From Source to Shelf

A food traceability website for following raw produce and manufactured batches through farms, factories, warehouses and retailers. PostgreSQL holds the inventory, transaction history and batch lineage behind every screen.

## What you can do

- Browse farms, facilities and retailers, with linked stock and transaction histories.
- Register participants and raw batches, manufacture finished batches, and record transfers.
- Explore a separate flowchart for each batch, including different batches of the same product.
- Simulate downstream defect impact without changing data, or confirm and resolve a saved report.
- Compare like-for-like transaction prices and separate retailer listing prices.
- Review source-linked price and manufacturing-yield anomaly observations.
- Ask supported questions in English, inspect executed SQL, and use optional local Ollama for broader questions.
- Dictate an editable request with supported browser speech recognition and prepare a confirmed transfer.

The eight destinations are **Overview, Farms, Factories & Warehouses, Retailers, Batch Explorer, Registration, Market and AI Assistant**. The left sidebar remains visible, including a labelled rail on narrow screens.

## Technology

| Layer | Tools |
| --- | --- |
| Interface | React, TypeScript, Vite, React Router, custom CSS |
| Batch graphs / charts | React Flow, Dagre, Recharts |
| API | FastAPI, SQLAlchemy Core, Pydantic, psycopg |
| Database | PostgreSQL 17, Alembic migrations |
| Anomaly models | scikit-learn Isolation Forest, NumPy, pandas, joblib |
| English queries | SQLGlot validation, optional OpenAI-compatible Ollama endpoint |
| Verification | pytest and Playwright |

## Data integrity

Inventory is calculated from recorded movements and manufacturing consumption. Transfers and manufacturing use atomic writes, database constraints and stock/chronology checks. Manufacturing creates a new finished batch linked to its actual input batches.

Defect impact follows time-aware downstream material paths. A displayed chart's bounds do not limit the global impact calculation. A warning indicates potential exposure, not laboratory confirmation.

Generated SQL runs through a restricted read-only database role and validation limits. Assistant transfers use a separate typed preview and confirmation, with stock checks and protection against retrying the same signed request.

## Run locally

See [HOW TO USE THE WEBSITE](HOW_TO_USE_THE_WEBSITE.md) for first-time Windows setup, startup commands and a walkthrough of every section.

For an already configured checkout, start the database from the repository root:

```powershell
docker compose up -d db
```

Start the API in one terminal:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Start the interface in another terminal from the repository root:

```powershell
Set-Location frontend
npm.cmd run dev
```

Open **http://127.0.0.1:5173**. API documentation is at **http://127.0.0.1:8000/docs**. The browser accesses the API through Vite's local proxy; database credentials stay on the backend.

## Repository layout

```text
backend/
  app/          API, business operations, queries, data generator and models
  alembic/      Database schema and incremental migrations
  tests/        Database and API tests
frontend/
  src/          Website pages, components and styles
  tests/        Browser journeys
scripts/
  setup_local.py   Generate private local configuration
  select_demo.py   Select the validated demonstration database
compose.yaml      Local PostgreSQL service
.env.example      Configuration keys without credentials
```

Only source, migrations, tests, dependency locks and setup files are versioned. Development reports, planning notes, credentials, generated datasets, model binaries, screenshots and database exports stay local. The demonstration dataset and model artifacts can be generated with the instructions in the usage guide.

## Scope and limitations

Demonstration businesses and transactions are synthetic. Retail offers are listings, not completed consumer sales. Model scores describe unusualness, not fraud probabilities, and synthetic evaluations do not establish real-world detection accuracy.

Browser speech support, microphone permission and recognition connectivity vary. Physical microphone recognition has not been verified on the author's laptop. Broader model questions may need rephrasing; unsupported requests are not guaranteed to work. The app is intended for local use; hosted deployment and multi-user authentication are not included.
