import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "ml-engine")]
import numpy as np
import pandas as pd
import drift


def test_psi_is_near_zero_for_same_distribution_and_large_for_a_shift():
    rng = np.random.default_rng(0)
    ref = drift.make_reference(rng.normal(0, 1, 5000))
    assert drift.psi(ref, rng.normal(0, 1, 5000)) < 0.05
    assert drift.status_for(drift.psi(ref, rng.normal(2.0, 1, 5000))) == "significant"
    assert drift.status_for(drift.psi(ref, rng.normal(0.35, 1, 5000))) in ("moderate", "stable")


def test_psi_handles_constant_and_empty_inputs():
    ref = drift.make_reference([5.0] * 100)                    # all training values identical -> a single bin
    assert drift.psi(ref, [5.0] * 50) < 0.01
    assert np.isnan(drift.psi(ref, []))


def test_realised_auc_refuses_to_claim_without_enough_outcomes():
    assert drift.realised_auc([0, 1, 0, 1], [0.1, 0.9, 0.2, 0.8]) is None          # too few
    assert drift.realised_auc([1] * 60, [0.5] * 60) is None                         # one class only
    y = [0, 1] * 40
    assert drift.realised_auc(y, [0.9 if v == 1 else 0.1 for v in y]) == 1.0


def test_verdict_recommends_retrain_on_significant_shift_or_auc_drop():
    df_ref = pd.DataFrame({"a": np.arange(1000.0)})
    ref = drift.build_reference(df_ref, ["a"], np.linspace(0, 1, 1000))
    shifted = drift.compare(ref, pd.DataFrame({"a": np.arange(1000.0) + 800}), list(np.linspace(0, 1, 100)))
    status, retrain, reasons = drift.verdict(shifted, None, 0.7)
    assert status == "significant" and retrain and "a" in reasons[0]
    same = drift.compare(ref, df_ref, list(np.linspace(0, 1, 1000)))
    assert drift.verdict(same, None, 0.7) == ("stable", False, [])
    assert drift.verdict(same, 0.55, 0.70)[1] is True                                # realised AUC fell > 0.05
    assert drift.verdict(same, 0.68, 0.70)[1] is False


def test_drift_check_endpoint_stores_report_and_never_retrains(client, H):
    from app.db import SessionLocal
    from app import models as m
    with SessionLocal() as db:
        active_before = db.query(m.AIModelVersion).filter_by(module="customer_activation", is_active=True).one().version
    assert client.post("/api/ai/drift/check", headers=H["viewer"]).status_code == 403
    r = client.post("/api/ai/drift/check", headers=H["analyst"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] in ("stable", "moderate", "significant")
    rep = client.get("/api/ai/drift", headers=H["analyst"]).json()[0]
    assert set(rep["details"]["features"]) >= {"recency_days", "monetary_12m"} and rep["n_current"] > 0
    assert rep["realised_auc"] is None and "not measurable" in rep["details"]["realised_note"]   # honest: nothing matured yet
    with SessionLocal() as db:
        assert db.query(m.AIModelVersion).filter_by(module="customer_activation", is_active=True).one().version == active_before
    models = client.get("/api/ai/models", headers=H["analyst"]).json()
    assert all("drift_reference" not in v["metrics"] for v in models)
    logged = client.get("/api/audit-logs?action=drift_check_run", headers=H["admin"]).json()
    assert logged and "psi" not in str(logged[0]["detail"])


def test_cli_reports_exit_code_and_does_not_retrain_without_flag(client, capsys):
    sys.path[:0] = [str(ROOT / "scripts")]
    import drift_check
    from app.db import SessionLocal
    from app import models as m
    with SessionLocal() as db:
        before = db.query(m.AIModelVersion).count()
    code = drift_check.main([])
    assert code in (0, 1) and "drift status:" in capsys.readouterr().out
    with SessionLocal() as db:
        assert db.query(m.AIModelVersion).count() == before
