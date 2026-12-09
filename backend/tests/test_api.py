from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from conftest import login
from sqlalchemy import func, select

from app.db import Batch, Consumption, DAY, Proposal, Session

BASE = "/api/v1"


def endpoint(entity):
    return BASE + entity


def wait(api, headers, response):
    import time
    assert response.status_code == 202, response.text
    identifier = response.json()["id"]
    for _ in range(120):
        job = api.get(endpoint("/jobs/" + identifier), headers=headers).json()
        if job["status"] == "completed":
            return job["result"]
        assert job["status"] != "failed", job
        time.sleep(.1)
    raise AssertionError("Background job did not complete")


def test_auth_roles_and_dataset(api):
    assert api.get(endpoint("/inventory")).status_code == 401
    assert api.post(endpoint("/auth/login"), json={"email": "admin@mediflow.demo", "password": "bad-password"}).status_code == 401
    admin = login(api)
    user = login(api, "manager")
    viewer = login(api, "viewer")
    assert api.get(endpoint("/inventory?facility_id=2"), headers=user).status_code == 403
    assert api.post(endpoint("/redistribution/optimize"), headers=viewer).status_code == 403
    assert api.get("/healthz").status_code == 200
    overview = api.get(endpoint("/dashboard/overview"), headers=admin).json()
    assert overview["kpis"]["facilities"] == 25 and overview["kpis"]["skus"] == 100
    assert overview["synthetic"]
    with Session() as db:
        assert db.scalar(select(func.count(Batch.id))) >= 2500
        assert db.scalar(select(func.count(Consumption.id))) >= 2500 * 14


def test_forecast_job_and_budget(api):
    admin = login(api)
    forecast = wait(api, admin, api.post(endpoint("/forecasts/generate?facility_id=1&medicine_id=1"), headers=admin))
    assert forecast["pairs"] == 1 and forecast["forecast_rows"] == 180
    for horizon in (7, 14, 30, 60):
        items = api.get(endpoint(f"/forecasts?facility_id=1&medicine_id=1&horizon={horizon}"), headers=admin).json()["items"]
        assert len(items) == horizon
    budget = api.get(endpoint("/procurement/budget"), headers=admin).json()
    assert 0 <= budget["recommended"] <= budget["budget"]
    data = api.get(endpoint("/forecasts/accuracy?facility_id=1&medicine_id=1"), headers=admin).json()
    assert sum(r["selected"] for r in data["items"]) == 1


def test_csv_is_atomic_and_scope_checked(api):
    auth = login(api)
    first = "facility_id,medicine_id,supplier_id,batch_number,quantity,manufacturing_date,expiry_date,unit_cost\n"
    values = f"1,100,1,TEST-INBOUND,30,{DAY() - timedelta(days=2)},{DAY() + timedelta(days=17)},35\n"
    csv = {"content": first + values}
    bad = api.post(endpoint("/inventory/import"), headers=auth, json={"content": first + values + "x,wrong\n"})
    assert bad.status_code == 422
    assert api.get(endpoint("/inventory?search=TEST-INBOUND"), headers=auth).json()["total"] == 0
    assert api.post(endpoint("/inventory/import"), headers=auth, json=csv).status_code == 201
    assert api.post(endpoint("/inventory/import"), headers=auth, json=csv).status_code == 409
    assert api.get(endpoint("/inventory?search=TEST-INBOUND"), headers=auth).json()["items"][0]["quantity"] == 30
    assert api.post(endpoint("/inventory/import"), headers=login(api, "inventory"),
                    json={"content": first + values.replace("1,100,1,", "2,100,1,")}).status_code == 403


def test_transfer_reserves_once_dispatches_receives_and_recalculates(api):
    auth = login(api)
    url = endpoint("/predictions/stockouts?facility_id=1&medicine_id=1")
    before_risk = api.get(url, headers=auth).json()["items"][0]
    assert 3 <= before_risk["days_remaining"] <= 5
    plans = api.get(endpoint("/redistribution/proposals?facility_id=1&medicine_id=1&status=pending_approval"), headers=auth).json()["items"]
    transfer = next(r for r in plans if r["source_facility_id"] == 2 and r["destination_facility_id"] == 1)
    path = endpoint(f"/redistribution/proposals/{transfer['id']}")
    batch_id, units = transfer["batch_id"], transfer["quantity"]
    assert api.post(path + "/dispatch", headers=auth).status_code == 409
    assert api.post(path + "/approve", headers=login(api, "manager")).status_code == 403

    def totals():
        with Session() as db:
            batch = db.get(Batch, batch_id)
            recipient = db.scalar(select(func.sum(Batch.quantity)).where(Batch.facility_id == 1, Batch.medicine_id == 1))
            return batch.quantity, batch.reserved_quantity, recipient

    donor, reserved, recipient = totals()
    with ThreadPoolExecutor(max_workers=2) as executor:
        approvals = list(executor.map(lambda _: api.post(path + "/approve", headers=auth), range(2)))
    assert all(r.status_code == 200 for r in approvals), [r.text for r in approvals]
    assert totals() == (donor, reserved + units, recipient)
    dispatch = api.post(path + "/dispatch", headers=auth)
    assert dispatch.status_code == 200, dispatch.text
    assert totals() == (donor - units, reserved, recipient)
    assert api.post(path + "/receive", headers=auth).json()["status"] == "received"
    assert totals() == (donor - units, reserved, recipient + units)
    assert api.post(path + "/simulate-completion", headers=auth).json()["status"] == "completed"
    assert api.post(path + "/simulate-completion", headers=auth).json()["status"] == "completed"
    assert totals() == (donor - units, reserved, recipient + units)
    after_risk = api.get(url, headers=auth).json()["items"][0]
    assert after_risk["estimated_shortage"] < before_risk["estimated_shortage"]


def test_simulation_isolation_and_grounded_copilot(api, monkeypatch):
    auth = login(api)
    unavailable_facility = api.post(
        endpoint("/simulation/run"), headers=auth, json={"scenario": "near_expiry", "facility_id": 999999}
    )
    assert unavailable_facility.status_code == 404
    with Session() as db:
        before = db.scalar(select(func.sum(Batch.quantity)))
        expiring = db.scalar(select(func.min(Batch.expiry_date)))
        statuses = db.execute(select(Proposal.status, func.count()).group_by(Proposal.status)).all()
    sim = wait(api, auth, api.post(endpoint("/simulation/run"), headers=auth,
                                  json={"scenario": "near_expiry", "duration": 14, "demand_increase": 30}))
    results = api.get(endpoint(f"/simulation/results/{sim['result_id']}"), headers=auth).json()
    assert len(results["baseline_results"]["timeline"]) == 14
    assert len(results["optimized_results"]["timeline"]) == 14
    assert results["scenario_parameters"]["demand_increase"] == 30
    with Session() as db:
        assert db.scalar(select(func.sum(Batch.quantity))) == before
        assert db.scalar(select(func.min(Batch.expiry_date))) == expiring
        assert db.execute(select(Proposal.status, func.count()).group_by(Proposal.status)).all() == statuses
    monkeypatch.setenv("AI_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("AI_MODEL", "unavailable")
    monkeypatch.setenv("AI_API_KEY", "test-fixture")
    answer = api.post(endpoint("/ai/chat"), headers=auth,
                      json={"question": "What happens if medicine demand increases by 30%?"}).json()
    assert answer["tool"] == "get_simulation_results"
    assert answer["rows"] and answer["evidence"]
    csv = api.get(endpoint(f"/reports/export?kind=simulation&simulation_id={sim['result_id']}"), headers=auth)
    assert csv.status_code == 200 and "stockout_days" in csv.text


def test_expiry_and_scoped_graph(api):
    admin = login(api)
    early = api.get(endpoint("/expiry/risks?days=7"), headers=admin)
    later = api.get(endpoint("/expiry/risks?days=90"), headers=admin)
    assert early.status_code == later.status_code == 200
    assert early.json()["total"] <= later.json()["total"]
    manager = login(api, "manager")
    graph = api.get(endpoint("/network/graph?include_topology=true"), headers=manager).json()
    assert graph["facility_ids"] == [1]
    assert "facility:2" not in graph["topology"]["nodes"]
    assert {edge["relationship"] for edge in graph["topology"]["edges"]} >= {"STOCKS", "HOLDS", "SUPPLIES", "BELONGS_TO"}


def test_copilot_retains_scope_on_followups_and_revalidates_it(api):
    admin = login(api)
    manager = login(api, "manager")
    path = endpoint("/ai/chat")
    initial = api.post(path, headers=admin, json={"question": "Show inventory for Paracetamol at Aarogyam"}).json()
    assert initial["context"] == {"facility_id": 1, "medicine_id": 1}
    assert initial["rows"] and all(row["Facility"] == "Aarogyam Central Hospital" for row in initial["rows"])

    follow_up = api.post(path, headers=admin, json={"question": "And what transfer options are available?",
                                                 "context": initial["context"]}).json()
    assert follow_up["tool"] == "get_redistribution_options"
    assert follow_up["context"] == initial["context"]
    assert follow_up["evidence"][0]["href"] == "/redistribution?facility_id=1&medicine_id=1"

    network = api.post(path, headers=admin, json={"question": "And what is the network-wide health score?",
                                                "context": initial["context"]}).json()
    assert network["context"] == {"facility_id": None, "medicine_id": None}
    blocked = api.post(path, headers=manager, json={"question": "And what transfer options are available?",
                                                  "context": {"facility_id": 2, "medicine_id": 1}}).json()
    assert blocked["rows"] == blocked["evidence"] == []
    assert "assigned facility" in blocked["answer"]


def test_browser_session_and_cross_site_request_protection(api):
    from fastapi.testclient import TestClient

    credentials = {"email": "admin@mediflow.demo", "password": "MediFlowDemo!42"}
    browser = {"X-MediFlow-Request": "1"}
    path = endpoint("/auth/session")
    with TestClient(api.app, client=("browser-session-test", 50000)) as client:
        assert client.post(path, json=credentials).status_code == 403
        login_response = client.post(path, headers=browser, json=credentials)
        assert login_response.status_code == 200
        assert "access_token" not in login_response.json()
        cookie = login_response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert login_response.headers["cache-control"] == "no-store"
        preflight = {"Access-Control-Request-Method": "POST",
                     "Access-Control-Request-Headers": "content-type,x-mediflow-request"}
        trusted = client.options(path, headers={**preflight, "Origin": "http://localhost:3000"})
        assert trusted.headers["access-control-allow-credentials"] == "true"
        assert trusted.headers["access-control-allow-origin"] == "http://localhost:3000"
        untrusted = client.options(path, headers={**preflight, "Origin": "https://untrusted.example"})
        assert "access-control-allow-origin" not in untrusted.headers
        assert client.get(endpoint("/auth/me")).json()["role"] == "network_admin"
        question = {"question": "What is the network health score?"}
        assert client.post(endpoint("/ai/chat"), json=question).status_code == 403
        assert client.post(endpoint("/ai/chat"), headers=browser, json=question).status_code == 200
        assert client.delete(path, headers=browser).status_code == 204
        assert client.get(endpoint("/auth/me")).status_code == 401


def test_api_body_size_limit(api):
    oversized = api.post(endpoint("/inventory/import"), content=b" " * (8 * 1024 * 1024 + 1))
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "request_too_large"
