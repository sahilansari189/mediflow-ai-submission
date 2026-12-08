import os
from pathlib import Path
from tempfile import mkdtemp

import pytest

scratch = Path(mkdtemp(prefix="mediflow-tests-"))
os.environ["DATABASE_URL"] = os.getenv("MEDIFLOW_TEST_DATABASE_URL", f"sqlite:///{(scratch / 'test.db').as_posix()}")
os.environ["MODEL_DIR"] = str(scratch / "models")
os.environ["DEMO_MODE"] = "true"
os.environ["DEMO_PASSWORD"] = "MediFlowDemo!42"
os.environ["SCHEDULE_HOURS"] = "0"


@pytest.fixture(scope="session")
def api():
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from app.db import transaction
    from app.forecasting import generate
    from app.main import app
    from app.seed import seed

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    with transaction() as db:
        assert seed(db, 42, days=84)
    assert generate(medicine_id=1, write_artifacts=False)["pairs"] == 25
    with TestClient(app) as client:
        yield client


def login(client, role="admin"):
    response = client.post("/api/v1/auth/login", json={"email": f"{role}@mediflow.demo", "password": "MediFlowDemo!42"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
