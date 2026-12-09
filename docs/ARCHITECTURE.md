# Architecture and model assumptions

## Components and data flow

The Next.js App Router UI uses TanStack Query for authenticated reads and job status, Recharts for time series, and Leaflet for estimated network routes. The database is authoritative for all figures. The API reloads permissions and facility assignments from the database for each authenticated request.

The [API router](../backend/app/api.py) registers domain routers for sessions, network and inventory, demand and risk, transfer and procurement planning, analysis and reports, and administration. The [operations service](../backend/app/operations.py) owns transfer transitions and their planning refresh. The API commits the changes together and invalidates the dashboard cache after a successful commit.

The browser receives an HttpOnly, SameSite=Strict session cookie. Hosted mode also requires HTTPS and uses a host-only cookie with the `__Host-` prefix. Session creation, sign-out, and cookie-authenticated writes require the MediFlow request header. Cross-origin browser requests are limited to explicitly configured origins. API clients can use a bearer token issued by `/api/v1/auth/login`. Demo runs use a generated signing key when no dedicated key is configured.

The API caps request bodies at 8 MiB before JSON parsing. Database diagnostics omit bound parameter values. The frontend sets framing, content-type, referrer, and browser permission headers.

The FastAPI modular monolith uses SQLAlchemy, Alembic, PostgreSQL, and SQLite. Database constraints protect batch balances and identities. Inventory mutations, the transfer lifecycle, and their audit entries share a transaction. A locked policy row serializes inventory mutations across API workers. Approval reserves donor units, dispatch deducts and marks the proposal in transit, receipt creates recipient stock, and completion refreshes forecasts' inventory projections and optimization. Repeat completion requests preserve balances. Supplier and route data are synthetic, and only transfers and purchases inside the digital twin can be simulated.

The relational graph includes facilities, warehouses, medicine SKUs, batches, suppliers, and transportation paths. Its read-only topology is available at `/api/v1/network/graph?include_topology=true`. Route distance uses geographic coordinates with a road-length multiplier. Travel time and the route cost are estimated from the synthetic route record.

## Demand and inventory

Forecast inputs include weekly and annual calendar features, chronological lagged demand, and rolling observations. The synthetic generator exposes unconstrained demand in addition to observed consumption, so stockout days can be simulated without teaching the model that unmet demand disappeared. Imported batches that lack consumption history receive a zero-history fallback; they need history before a reliable forecast can be made.

Model evaluation uses two 14-day rolling-origin holdouts. MAE selects the winner and RMSE breaks metric ties. Each XGBoost holdout forecasts recursively. WAPE uses total demand as its denominator and is blank for zero total demand. Bias is mean forecast minus observed demand. A short series uses a transparent moving average with no empirical interval. For eligible models, the demand interval is a symmetric band based on the 80th percentile of absolute holdout error and clipped at zero. Its residuals are evaluated over 14-day holdouts. The service leaves stockout probability blank.

FEFO consumes the earliest eligible batch first. Same-day expiry is removed before demand, reserved stock is excluded from usable inventory, and confirmed deliveries are introduced before that day's demand. Open orders do not yet have an identified lot, so projections give those shipments a synthetic 365-day shelf life. Expiry analysis projects up to 90 days by repeating the last 30 forecast days beyond day 60. On-hand inventory is counted in SKU units. Pack sizes are distinct SKUs, so additional aggregation in the UI is best interpreted as inventory units across SKU positions.

## Redistribution and procurement

The CP-SAT planner constructs candidates only for identical SKUs with compatible quality, storage, and route. Durable stock must independently cover forecast demand and safety stock over the donor protection horizon. Approved reservations and in-transit commitments reduce capacity in the model. Candidate allocations are constrained across donors, batches, destinations, overlapping recipient time windows, storage headroom, and routes. The objective combines normalized severity, medicine criticality, proximity, expiry exposure, and transportation efficiency. Transport cost and travel time contribute per allocated unit. The engine reports the solver status when a time-limited call returns a feasible solution. Approval and dispatch independently revalidate hard constraints against current state.

The procurement engine measures forecast demand through supplier lead time and the coverage window, checks projected positions after confirmed deliveries, and accounts for cost-effective transfers. It applies supplier minimum quantities, reliability-adjusted lead time selection, and a shared INR budget. A budget-limited recommendation remains visible with its unmet requirement.

## Copilot and digital twin

The copilot routes questions to nine allowed read-only evidence tools. Follow-up phrases such as “and” let it reuse the previous facility and medicine. The server validates these identifiers against the catalog and the signed-in user's scope before querying records. A network-wide question clears the inherited filters. With an OpenAI-compatible endpoint configured, the provider selects from the allowlist. Only the current question is sent to the provider. All responses, numbers, and references are composed from local data by deterministic code. The same tool routing and response path works offline with a rule-based selection. Chat responses are returned as complete structured results.

The digital twin runs the same disrupted demand in both policies, reuses the FEFO projection service, and applies candidate transfers and procurement only in the intervention policy. It persists parameters and results independently of operational inventory. Its additional procurement-only estimate gives a cost benchmark for the redistribution policy. All financial and operational outcomes are simulated.

## Deployment considerations

The web worker owns the background job queue, local rate limiter, periodic scheduler, and dashboard cache. Use a single API worker for this MVP. Before running multiple replicas, move jobs, rate-limit counters, and the scheduler to shared infrastructure. Persist the model output directory if you want it available after container replacement. Facility heatmaps and route overlays work with synthetic records. OpenStreetMap base tiles require network access. Browser history is scoped to a session. The API supports CSV import and server-side authorization with six demo roles.
