from conftest import login


def test_login_rejects_bad_password(client):
    r = client.post("/api/auth/login", json={"email": "admin@brokeriq.demo", "password": "wrong"})
    assert r.status_code == 401


def test_requires_auth(client):
    assert client.get("/api/customers").status_code == 401


def test_rbac_viewer_cannot_see_customers_or_transcripts(client, H):
    assert client.get("/api/customers", headers=H["viewer"]).status_code == 403
    assert client.get("/api/calls/1/transcript", headers=H["viewer"]).status_code == 403
    assert client.get("/api/dashboard/executive", headers=H["viewer"]).status_code == 200


def test_rm_sees_only_own_book(client, H):
    r = client.get("/api/customers?limit=500", headers=H["rm"]).json()
    assert 0 < r["total"] < 500
    all_ids = {c["id"] for c in client.get("/api/customers?limit=500", headers=H["admin"]).json()["items"]}
    other = next(i for i in all_ids if i not in {c["id"] for c in r["items"]})
    assert client.get(f"/api/customers/{other}", headers=H["rm"]).status_code == 403


def test_pii_masked_for_analyst_visible_for_rm(client, H):
    a = client.get("/api/customers?limit=1", headers=H["analyst"]).json()["items"][0]
    r = client.get("/api/customers?limit=1", headers=H["admin"]).json()["items"][0]
    assert "***" in a["email"] and "***" not in r["email"]
    assert a["phone"].startswith("*")


def test_audit_trail_records_logins_and_access(client, H):
    logs = client.get("/api/audit-logs?limit=500", headers=H["compliance"]).json()
    assert any(l["action"] == "login" for l in logs)
    assert client.get("/api/audit-logs", headers=H["rm"]).status_code == 403


def test_user_management_admin_only(client, H):
    body = {"email": "x@y.z", "full_name": "X", "password": "short", "role": "Data Analyst"}
    assert client.post("/api/users", json=body, headers=H["manager"]).status_code == 403
    assert client.post("/api/users", json=body, headers=H["admin"]).status_code == 422  # weak password
