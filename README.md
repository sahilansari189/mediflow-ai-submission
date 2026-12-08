# MediFlow AI

**Vertical** — Healthcare operations and medicine supply chains. MediFlow AI helps facility managers and supply-chain teams notice shortages early, protect donor inventory, and reduce avoidable expiry.

Start in **AI Copilot** with “Show inventory for Paracetamol at Aarogyam,” then ask “And what transfer options are available?” The assistant retains the facility and medicine on the follow-up, checks your role and facility scope on the server, and links to computed transfer evidence. It runs without a paid AI API key.

## Approach and decision logic

1. Demand history feeds moving-average, exponential-smoothing, and XGBoost forecasts. Two chronological holdouts compare the models before the lowest-error eligible forecast is selected.
2. The planner projects stock by batch using first-expiry, first-out (FEFO), reserved units, and confirmed receipts. It identifies shortage dates and batches likely to remain unused at expiry.
3. OR-Tools proposes transfers subject to exact-SKU matches, donor safety stock, recipient demand, shelf life, storage compatibility, and route capacity. Procurement accounts for viable transfers and recommends purchases within the available budget.
4. The copilot routes questions to allowlisted read-only tools and composes answers from the returned records. It carries validated facility and medicine identifiers between follow-up questions. A network-wide request clears the inherited filters, while facility accounts remain scoped to their assigned facility.
5. Authorized users can approve transfers, reserve inventory, and simulate receipt. The digital twin compares baseline and intervention outcomes under the same demand assumptions.

## How it works

The Next.js frontend calls a versioned FastAPI API. SQLAlchemy services own forecasts, inventory movements, and audit events. PostgreSQL is the default for Docker, with SQLite available for local development. Approval, stock adjustments, and audit entries share database transactions. The assistant uses seeded scenario data and computed forecasts, with an optional provider for intent selection.

## Assumptions and limitations

- All facilities, inventory, and flows are synthetic. The application supports operations planning and simulated transactions.
- Travel times are estimates and financial values are in INR. Inventory is recorded in whole SKU units, including pack variants.
- Uncertainty bands come from held-out forecast residuals. Stockout probability remains unset pending calibration.
- The MVP uses a single API worker for scheduling and background jobs. The local demo accounts are for localhost; hosted mode uses a private administrator account.

## Evaluation guide

| Area | Where to look |
| --- | --- |
| Code quality | [Backend services](backend/app) and [architecture and model assumptions](docs/ARCHITECTURE.md) |
| Security | [Browser sessions and authorization](backend/app/auth.py), [transactional inventory operations](backend/app/operations.py), and [API tests](backend/tests/test_api.py) |
| Efficiency | [Measured latency and optimization](docs/VERIFICATION.md) |
| Testing | [CI workflow](.github/workflows/ci.yml), [backend tests](backend/tests), and [Playwright walkthrough](frontend/tests/demo.spec.ts) |
| Accessibility | Keyboard navigation, labeled inputs, semantic tables, reduced-motion support, and responsive light and dark views |
| Problem alignment | The walkthrough follows an actual forecasted shortage through a proposed transfer, approval, and simulated receipt. |

## Run with Docker

From the repository root, run:

```sh
docker compose up --build
```

Open [MediFlow](http://localhost:3000) and use [API documentation](http://localhost:8000/docs) for the versioned REST endpoints. Compose starts PostgreSQL, runs Alembic, seeds the synthetic dataset, and trains the first set of forecasts. Allow several minutes on the first boot. Subsequent starts reuse the database and model volume.

Select **Sign in as demo administrator** or enter `admin@mediflow.demo` with `MediFlowDemo!42`. The same demo password applies to `manager@mediflow.demo`, `inventory@mediflow.demo`, `procurement@mediflow.demo`, `analyst@mediflow.demo`, and `viewer@mediflow.demo`. The facility and inventory manager accounts are scoped to Aarogyam Central Hospital.

## Run locally with SQLite

Use Python 3.12 and Node.js 24 LTS. From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
cd backend
..\.venv\Scripts\python.exe -m scripts.bootstrap
..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

On macOS or Linux, substitute `../.venv/bin/python` for the executable inside `backend`. Start the frontend in a second terminal:

```sh
cd frontend
npm ci
npm run dev
```

SQLite lives at `backend/mediflow.db` by default. Set `DATABASE_URL` before bootstrapping to use another database. The seed creates 25 fictional facilities, 100 medicine SKUs, 20 suppliers, 365 days of demand and consumption per stocked position, transportation routes, batch inventory, inventory movements, and historical and confirmed purchase orders.

Use the same hostname for the local UI and API, such as `localhost` on both ports, so the browser can send the session cookie. Hosted mode uses the Vercel HTTPS rewrite described in the deployment guide.

## Walk through the demo

1. Sign in as the network administrator. The Command Center displays the database-derived network totals.
2. Open **Predictive Intelligence** and select **Aarogyam Central Hospital** and **Paracetamol 500 mg**. The initial scenario has 5 usable units and projects its first unmet demand in about four days. The forecast compares moving average, exponential smoothing, and XGBoost using the same historical holdouts.
3. Open **Redistribution**, filter by the same facility and medicine, and choose the proposal from **Shantivan Medical Centre**. Review the batch's expiry, donor coverage, estimated delivery, and before-and-after timeline. OR-Tools calculates the quantity during optimization.
4. Choose **Approve transfer** to reserve stock. Choose **Simulate completion** to dispatch, receive, and recalculate. The status becomes **Completed**. The inventory and stockout forecast now reflect the receipt. Each transition creates an audit entry.
5. Ask **AI Copilot** why Aarogyam is running out of Paracetamol. Links take you to the matching prediction records. In **Simulation Lab**, run a 30% demand surge and export the comparison as CSV.
6. Use **Expiry Intelligence**, **Procurement**, and **Reports & Analytics** to review the remaining exposure, budgeted recommendations, and printable reports.

The scripted reset destroys records in the configured demo database. Use it on a dedicated synthetic database when you want to replay the initial scenario. Run these commands from `backend` with the virtual environment active:

```sh
python -m scripts.bootstrap --reset-synthetic --yes --seed 42
python -m scripts.export_data
python -m scripts.forecast --facility 1 --medicine 1
```

Set `MEDIFLOW_AS_OF` to an ISO date on the seed and API processes to reproduce absolute calendar dates. Otherwise the synthetic history is anchored to the machine's current date.

## Verify and deploy

Run `python -m pytest -q` from `backend`. An isolated SQLite database is created for each test session. Set `MEDIFLOW_TEST_DATABASE_URL` to an **empty, disposable PostgreSQL database** to run the same tests against PostgreSQL.

For browser tests, use a freshly seeded demo database. The transfer test changes inventory. Run `npm run build`, `npx playwright install chromium`, and `npm run e2e` from `frontend`. Set `PW_PYTHON` to the absolute virtual environment executable if it is outside PATH. The matching Playwright setup and PostgreSQL test matrix are in GitHub Actions.

For hosting, follow the [Render and Vercel deployment guide](docs/DEPLOYMENT.md). It uses a fresh PostgreSQL database, synthetic records, and a private administrator account.

See the [architecture and model assumptions](docs/ARCHITECTURE.md), [implementation log](docs/IMPLEMENTATION_PLAN.md), and [performance measurements](docs/VERIFICATION.md).
