# MediFlow AI repository guide

The Next.js frontend consumes the FastAPI REST API. Backend services own inventory accounting, forecasts, optimization, and explanations. SQLAlchemy models and Alembic migrations define persistent data. Keep all scenarios synthetic and use deterministic seeds in tests. Apply facility scope on the server and keep stock mutations, workflow transitions, and audit rows in one transaction. Use integer stock units, date-based FEFO, and INR. Document changes and run pytest, TypeScript checks, and the Playwright walkthrough before delivery.
