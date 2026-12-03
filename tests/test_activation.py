import sys
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "ai-services"), str(ROOT / "ml-engine"), str(ROOT / "data-engineering")]
import synthetic, propensity as P
from customer_activation.rfm import dormancy_status, rfm_table


def test_dormancy_rule_is_configurable():
    assert dormancy_status(100, 90) == "dormant"
    assert dormancy_status(60, 90) == "at_risk"
    assert dormancy_status(10, 90) == "active"
    assert dormancy_status(60, 45) == "dormant"


def test_rfm_ignores_future_transactions():
    cust = pd.DataFrame({"customer_id": range(1, 11)})
    t = pd.DataFrame({"customer_id": [1, 1, 2], "traded_on": pd.to_datetime(["2026-01-01", "2026-03-01", "2026-06-01"]),
                      "brokerage": [10.0, 10.0, 99.0]})
    out = rfm_table(t, cust, pd.Timestamp("2026-02-01"))
    assert out.loc[out.customer_id == 1, "frequency"].iloc[0] == 1      # March trade not visible
    assert out.loc[out.customer_id == 2, "frequency"].iloc[0] == 0      # June trade not visible


def test_features_never_use_future_rows_and_labels_are_future_only():
    d = synthetic.generate(300, seed=3)
    asof = pd.Timestamp(d["end"]) - pd.Timedelta(days=120)
    snap = P.build_snapshot(d["customers"], d["txns"], d["acts"], d["accounts"], asof, 90, 60)
    truncated = d["txns"][d["txns"].traded_on <= asof]
    snap2 = P.build_snapshot(d["customers"], truncated, d["acts"][d["acts"].activity_on <= asof], d["accounts"], asof, 90, 60, with_label=False)
    cols = [c for c in P.FEATURES]
    a = snap.set_index("customer_id")[cols].sort_index()
    b = snap2.set_index("customer_id")[cols].sort_index()
    pd.testing.assert_frame_equal(a, b)   # identical features with and without future data => no look-ahead


def test_training_is_temporal_and_reports_honest_metrics():
    d = synthetic.generate(900, seed=5)
    res = P.train(d["customers"], d["txns"], d["acts"], d["accounts"], pd.Timestamp(d["end"]))
    m = res.metrics
    assert "temporal" in m["validation"] and "synthetic" in m["data_origin"]
    assert 0.4 < m["roc_auc"] < 1.0
    assert pd.Timestamp(m["val_snapshot"]) + pd.Timedelta(days=m["horizon_days"]) <= pd.Timestamp(d["end"])  # label window elapsed


def test_dormant_list_and_predictions_flagged_predicted(client, H):
    r = client.get("/api/dormant?limit=5", headers=H["analyst"]).json()
    assert r["total"] > 0
    it = r["items"][0]
    assert it["value_kind"] == "predicted" and 0 <= it["reactivation_prob"] <= 1 and it["top_factors"]
    assert r["items"] == sorted(r["items"], key=lambda x: -x["priority_score"])


def test_campaign_excludes_no_consent_and_reserves_holdout(client, H):
    r = client.post("/api/campaigns", json={"name": "T", "channel": "call", "max_targets": 100, "cost_per_contact": 10},
                    headers=H["manager"])
    assert r.status_code == 200
    cid = r.json()["id"]
    from app.db import SessionLocal
    from app import models as m
    with SessionLocal() as db:
        ts = db.query(m.CampaignTarget).filter_by(campaign_id=cid).all()
        assert ts and any(t.is_control for t in ts)
        for t in ts:
            c = db.get(m.Customer, t.customer_id)
            assert c.consent_marketing and not c.do_not_contact


def test_campaign_results_are_labelled_simulated_with_synthetic_data(client, H):
    res = client.get("/api/campaigns/1/results", headers=H["analyst"]).json()
    assert res["value_kind"] == "simulated" and res["control"] > 0
    assert res["cost"] == 5000 + 45 * res["treated"]


def test_only_privileged_roles_manage_campaigns(client, H):
    assert client.post("/api/campaigns", json={"name": "x", "channel": "call"}, headers=H["rm"]).status_code == 403
