"""Synthetic data generator for BrokerIQ demos. Entirely artificial - no real person or firm.

Latent structure (so a model has something real to learn, without trivial leakage):
  * each customer has `engagement` (how often they trade when active) and `warmth` (how much
    they keep interacting - logins, research views - even while not trading);
  * monthly state machine active<->dormant; P(dormant->active) rises with warmth and decays
    with time spent dormant.
A past win-back campaign (treated vs. holdout control) is simulated with a modest uplift. Because the
whole dataset is synthetic, every campaign outcome derived from it is labelled "simulated" in the UI.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

CITIES = ["Mumbai", "Pune", "Delhi", "Bengaluru", "Chennai", "Hyderabad", "Ahmedabad", "Kolkata", "Jaipur", "Surat"]
FIRST = ["Aarav", "Vivaan", "Aditya", "Diya", "Ananya", "Ishaan", "Kavya", "Rohan", "Meera", "Arjun", "Sneha",
         "Karan", "Neha", "Rahul", "Pooja", "Vikram", "Isha", "Nikhil", "Riya", "Sanjay", "Tanvi", "Manish"]
LAST = ["Sharma", "Patil", "Mehta", "Iyer", "Reddy", "Khan", "Nair", "Gupta", "Desai", "Joshi", "Singh", "Kulkarni"]
INSTR = ["NIFTY-FUT", "RELIANCE", "TCS", "HDFCBANK", "INFY", "ITC", "SBIN", "BANKNIFTY-OPT", "MF-LARGECAP", "MF-FLEXI"]
ACT_TYPES = ["app_login", "research_view", "watchlist_edit", "funds_query", "support_contact"]
BRANCHES = ["Mumbai-HQ", "Pune", "Bengaluru"]


def generate(n_customers: int = 1500, seed: int = 7, end: date | None = None, months: int = 30) -> dict:
    rng = np.random.default_rng(seed)
    end = end or date.today()
    start = end - timedelta(days=months * 30)

    # ---- advisors
    adv_rows = []
    for i in range(12):
        adv_rows.append(dict(id=i + 1, code=f"ADV{i+1:03d}", full_name=f"{FIRST[(i*3) % len(FIRST)]} {LAST[(i*5) % len(LAST)]}",
                             branch=BRANCHES[i % 3], manager_id=None if i < 3 else (i % 3) + 1))
    advisors = pd.DataFrame(adv_rows)

    # ---- customers
    n = n_customers
    onboard_offset = rng.integers(-1500, months * 30 - 120, n)  # some before window start
    cust = pd.DataFrame({
        "customer_id": np.arange(1, n + 1),
        "client_code": [f"C{100000 + i}" for i in range(n)],
        "full_name": [f"{rng.choice(FIRST)} {rng.choice(LAST)}" for _ in range(n)],
        "city": rng.choice(CITIES, n),
        "age_band": rng.choice(["18-25", "26-35", "36-45", "46-55", "56+"], n, p=[.1, .32, .28, .18, .12]),
        "onboarded_on": [start + timedelta(days=int(o)) for o in onboard_offset],
        "risk_profile": rng.choice(["conservative", "moderate", "aggressive"], n, p=[.25, .5, .25]),
        "pref_channel": rng.choice(["call", "whatsapp", "email", "sms"], n, p=[.4, .3, .2, .1]),
    })
    cust["email"] = [f"{c.lower()}@example.invalid" for c in cust.client_code]
    cust["phone"] = [f"+9190000{rng.integers(10000, 99999)}" for _ in range(n)]
    cust["consent_marketing"] = rng.random(n) > 0.08
    cust["consent_call_recording"] = rng.random(n) > 0.05
    cust["do_not_contact"] = rng.random(n) < 0.02
    cust["onboarded_on"] = pd.to_datetime(cust.onboarded_on)

    engagement = rng.beta(2, 3, n) * 14 + 0.5       # mean trades/month when active
    warmth = rng.beta(1.5, 3.5, n)
    p_drop = 0.05 + (1 - np.clip(engagement / 14, 0, 1)) * 0.06
    avg_ticket = np.exp(rng.normal(11.2, 0.8, n))  # INR turnover per trade

    accounts_rows, txn_rows, act_rows = [], [], []
    acct_id = 1
    for i in range(n):
        segs = rng.choice(["equity", "derivatives", "mutual_fund"], size=rng.integers(1, 3), replace=False)
        for sgm in segs:
            accounts_rows.append(dict(id=acct_id, customer_id=i + 1, account_no=f"{900000000 + acct_id}", segment=sgm,
                                      opened_on=cust.onboarded_on[i].date(), balance=float(np.exp(rng.normal(11, 1.1))),
                                      is_active=True))
            acct_id += 1
    accounts = pd.DataFrame(accounts_rows)
    acct_by_cust = accounts.groupby("customer_id").id.apply(list).to_dict()

    for i in range(n):
        cid = i + 1
        active = rng.random() < 0.8
        dormant_months = 0
        for mth in range(months):
            m_start = start + timedelta(days=mth * 30)
            if pd.Timestamp(m_start + timedelta(days=29)) < cust.onboarded_on[i]:
                continue
            if active:
                k = rng.poisson(engagement[i])
                for _ in range(k):
                    d = m_start + timedelta(days=int(rng.integers(0, 30)))
                    if pd.Timestamp(d) < cust.onboarded_on[i] or d > end:
                        continue
                    t = float(avg_ticket[i] * np.exp(rng.normal(0, 0.5)))
                    txn_rows.append((cid, int(rng.choice(acct_by_cust[cid])), d, rng.choice(["BUY", "SELL"]),
                                     str(rng.choice(INSTR)), t, t * float(rng.uniform(0.0004, 0.003))))
                for _ in range(rng.poisson(6 + 8 * warmth[i])):
                    act_rows.append((cid, m_start + timedelta(days=int(rng.integers(0, 30))), str(rng.choice(ACT_TYPES[:3]))))
                if rng.random() < p_drop[i]:
                    active, dormant_months = False, 0
            else:
                dormant_months += 1
                for _ in range(rng.poisson(0.2 + 5 * warmth[i] ** 1.5)):
                    act_rows.append((cid, m_start + timedelta(days=int(rng.integers(0, 30))), str(rng.choice(ACT_TYPES))))
                p_react = (0.02 + 0.28 * warmth[i] ** 1.2) * np.exp(-dormant_months / 9)
                if rng.random() < p_react:
                    active = True

    txns = pd.DataFrame(txn_rows, columns=["customer_id", "account_id", "traded_on", "side", "instrument", "turnover", "brokerage"])
    acts = pd.DataFrame(act_rows, columns=["customer_id", "activity_on", "activity_type"])
    acts = acts[acts.activity_on <= end]

    # ---- simulated historical win-back campaign (treated vs. holdout control)
    camp_date = end - timedelta(days=75)
    ts = pd.to_datetime(txns.traded_on)
    last_before = txns[ts <= pd.Timestamp(camp_date)].groupby("customer_id").traded_on.max()
    cdate = pd.Timestamp(camp_date)
    dormant_ids = [cid for cid in cust.customer_id
                   if (cust.onboarded_on[cid - 1] <= cdate - pd.Timedelta(days=100))
                   and (cid not in last_before.index or (cdate - pd.Timestamp(last_before[cid])).days >= 90)
                   and cust.consent_marketing[cid - 1] and not cust.do_not_contact[cid - 1]]
    pick = rng.choice(dormant_ids, size=min(360, len(dormant_ids)), replace=False)
    is_ctrl = rng.random(len(pick)) < 0.2
    uplift_rows = []
    for cid, ctrl in zip(pick, is_ctrl):
        if not ctrl and rng.random() < 0.10:   # simulated treatment effect: +10pp reactivation among treated
            for _ in range(int(rng.integers(2, 7))):
                d = camp_date + timedelta(days=int(rng.integers(3, 60)))
                if d <= end:
                    t = float(avg_ticket[cid - 1] * np.exp(rng.normal(0, 0.4)))
                    uplift_rows.append((int(cid), int(rng.choice(acct_by_cust[cid])), d, "BUY", str(rng.choice(INSTR)), t,
                                        t * float(rng.uniform(0.0004, 0.003))))
    if uplift_rows:
        txns = pd.concat([txns, pd.DataFrame(uplift_rows, columns=txns.columns)], ignore_index=True)
    campaign_targets = pd.DataFrame({
        "customer_id": pick, "is_control": is_ctrl, "contacted_on": [camp_date + timedelta(days=int(rng.integers(0, 10))) for _ in pick]})

    txns["traded_on"] = pd.to_datetime(txns.traded_on)
    acts["activity_on"] = pd.to_datetime(acts.activity_on)
    return dict(advisors=advisors, customers=cust, accounts=accounts, txns=txns, acts=acts,
                campaign_targets=campaign_targets, campaign_date=camp_date, end=end)
