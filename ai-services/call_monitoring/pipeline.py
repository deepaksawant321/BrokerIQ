"""Module B: speech-to-text, rule engine, LLM conversation analysis, alert merge.

Design principle: nothing here asserts a regulatory violation. Rule hits and LLM flags are
POTENTIAL RISKS that require human review (Compliance Officer) before any conclusion is drawn.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import httpx

from call_monitoring.demo_scripts import SCRIPTS

SEV_ORDER = {"low": 1, "medium": 2, "high": 3, "critical": 4}

DEFAULT_RULES = [
    dict(code="MS-001", category="mis_selling", severity="high",
         description="Unsuitable / safety assurance about leveraged or derivative products",
         patterns=[r"completely safe", r"no risk( at all)?", r"nothing to worry", r"don'?t worry,? (this|it) is"]),
    dict(code="MC-001", category="misleading_claim", severity="critical",
         description="Guaranteed or assured returns",
         patterns=[r"guarantee[sd]? (you )?(returns?|profit)", r"i guarantee", r"assured (returns?|profit)",
                   r"sure[- ]?shot", r"you will get similar returns", r"will come back for sure"]),
    dict(code="PS-001", category="prohibited_statement", severity="critical",
         description="Inside information / market-abuse indications",
         patterns=[r"inside information", r"insider", r"nobody will know", r"don'?t tell anyone"]),
    dict(code="PR-001", category="pressure_selling", severity="medium",
         description="Undue urgency or pressure",
         patterns=[r"you must decide today", r"no time to think", r"offer closes tonight", r"decide today"]),
    dict(code="PR-002", category="unauthorised_trading", severity="high",
         description="Discretionary trading without client authorisation or documentation",
         patterns=[r"i will place the trades for you", r"no need for any forms", r"give me the go ahead"]),
    dict(code="CT-001", category="conduct", severity="medium",
         description="Disrespectful or aggressive conduct toward customer",
         patterns=[r"you are being foolish", r"that was your mistake", r"you are wasting"]),
]

# Positive-quality indicators (transparent checklist used for the call quality score)
QUALITY_CHECKS = {
    "greeting": r"\b(good (morning|afternoon|evening)|hello|hi|thank you for calling)\b",
    "risk_disclosure": r"(market risk|returns are never guaranteed|subject to market risk|carry risk)",
    "recording_disclosure": r"(call is (being )?recorded|recorded for quality)",
    "courtesy": r"\b(thank you|please|sorry|happy to help)\b",
    "next_step": r"(i will (email|send|follow up)|follow up|you will get)",
}


@dataclass
class Segment:
    idx: int
    speaker: str
    start: float
    text: str


# --------------------------------------------------------------------------------------- STT
def transcribe(audio: bytes, filename: str, provider: str, openai_key: str, scenario: str | None = None):
    """Returns (segments, provider_name, is_mock, language)."""
    if provider == "auto":
        provider = "openai-whisper" if openai_key else "mock"
    if provider == "openai-whisper" and openai_key:
        r = httpx.post("https://api.openai.com/v1/audio/transcriptions",
                       headers={"Authorization": f"Bearer {openai_key}"},
                       files={"file": (filename, audio)}, data={"model": "whisper-1", "response_format": "verbose_json"},
                       timeout=300)
        r.raise_for_status()
        j = r.json()
        # Whisper does not diarise: speakers stay unlabelled rather than being guessed.
        segs = [Segment(i, "unlabelled", float(s["start"]), s["text"].strip()) for i, s in enumerate(j.get("segments", []))]
        return segs, "openai-whisper", False, j.get("language", "en")
    names = list(SCRIPTS)
    key = scenario if scenario in SCRIPTS else names[int(hashlib.sha256(audio).hexdigest(), 16) % len(names)]
    t, segs = 0.0, []
    for i, (sp, tx) in enumerate(SCRIPTS[key]):
        segs.append(Segment(i, sp, round(t, 1), tx))
        t += 4 + len(tx) / 14
    return segs, f"mock-stt:{key}", True, "en"


# ----------------------------------------------------------------------------------- rule engine
def run_rules(segs: list[Segment], rules: list[dict]) -> list[dict]:
    hits = []
    for s in segs:
        if s.speaker.lower() == "customer":
            continue  # rules target advisor statements; "unlabelled" speakers are checked too
        low = s.text.lower()
        for r in rules:
            for pat in r["patterns"]:
                if re.search(pat, low):
                    hits.append(dict(rule_id=r.get("id"), rule_code=r["code"], category=r["category"],
                                     severity=r["severity"], excerpt=s.text, ts=s.start, seg_idx=s.idx,
                                     explanation=f"Matched approved rule {r['code']}: {r['description']}.",
                                     source="rule", confidence=None, validation="rule_matched_pending_human_review"))
                    break
    return hits


def quality_score(segs: list[Segment]) -> tuple[float, dict]:
    text = " ".join(s.text.lower() for s in segs)
    res = {k: bool(re.search(p, text)) for k, p in QUALITY_CHECKS.items()}
    adv = sum(len(s.text.split()) for s in segs if s.speaker.lower() == "advisor")
    cust = sum(len(s.text.split()) for s in segs if s.speaker.lower() == "customer")
    ratio = adv / max(adv + cust, 1)
    res["balanced_talk_ratio"] = 0.3 <= ratio <= 0.75 if cust else True
    return round(100 * sum(res.values()) / len(res), 1), {**res, "advisor_talk_ratio": round(ratio, 2)}


# ----------------------------------------------------------------------------- LLM analysis
SYSTEM = ("You are a compliance analytics assistant for a stock broking firm. Analyse the call transcript. "
          "Return JSON only: {summary, sentiment(positive|neutral|negative), flags:[{category, severity(low|medium|high|critical), "
          "excerpt (EXACT quote from transcript), explanation, confidence (0-1)}]}. Flags are potential risks for human review, "
          "never legal conclusions. Do not invent quotes.")


def analyse_with_llm(llm, segs: list[Segment], user_id=None):
    transcript = "\n".join(f"[{s.start:.0f}s] {s.speaker}: {s.text}" for s in segs)

    def mock() -> str:
        import json
        low = transcript.lower()
        neg = sum(w in low for w in ["foolish", "mistake", "lost money", "not comfortable", "wasting"])
        pos = sum(w in low for w in ["thank", "happy to help", "sure, send", "sounds good"])
        sentiment = "negative" if neg > pos else "positive" if pos > neg else "neutral"
        adv = [s for s in segs if s.speaker.lower() == "advisor"]
        cust = [s for s in segs if s.speaker.lower() == "customer"]
        summary = (f"[MOCK SUMMARY] Advisor opened: \"{adv[0].text[:90]}\". "
                   f"Customer said: \"{cust[0].text[:90] if cust else 'n/a'}\". {len(segs)} turns; tone {sentiment}.") if adv else "[MOCK SUMMARY] No advisor turns."
        return json.dumps({"summary": summary, "sentiment": sentiment, "flags": []})  # mock LLM raises no flags

    data, res = llm.complete_json(module="call_monitoring", system=SYSTEM, prompt=transcript, mock=mock, user_id=user_id)
    flags = []
    full = " ".join(s.text for s in segs).lower()
    for f in data.get("flags", []) if isinstance(data, dict) else []:
        ex = str(f.get("excerpt", ""))
        found = ex.lower()[:200] in full if ex else False
        seg = next((s for s in segs if ex and ex.lower()[:60] in s.text.lower()), None)
        flags.append(dict(rule_id=None, rule_code=None, category=str(f.get("category", "other")),
                          severity=f.get("severity", "medium") if f.get("severity") in SEV_ORDER else "medium",
                          excerpt=ex, ts=seg.start if seg else 0.0, seg_idx=seg.idx if seg else None,
                          explanation=str(f.get("explanation", "")), source="llm",
                          confidence=float(f.get("confidence", 0.5) or 0.5),
                          validation="llm_flag_excerpt_verified" if found else "llm_flag_excerpt_NOT_FOUND_in_transcript"))
    return data, res, flags


def merge_alerts(rule_hits: list[dict], llm_flags: list[dict]) -> list[dict]:
    """Same segment + same category => one alert sourced 'rule+llm' (higher assurance)."""
    out = list(rule_hits)
    for f in llm_flags:
        twin = next((h for h in out if h["seg_idx"] is not None and h["seg_idx"] == f["seg_idx"] and h["category"] == f["category"]), None)
        if twin:
            twin["source"], twin["confidence"] = "rule+llm", f["confidence"]
        else:
            out.append(f)
    return out


def overall_risk(alerts: list[dict]) -> str:
    if not alerts:
        return "none"
    return max((a["severity"] for a in alerts), key=lambda s: SEV_ORDER[s])
