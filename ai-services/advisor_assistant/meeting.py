"""Advisor meeting summaries (ADV-1).

An advisor pastes their notes from a customer meeting/call; this module turns them into a structured record.

Design rules (enforced in code):
  * Key points, action items and concerns are EXTRACTED verbatim from the notes - never generated - so nothing can be
    invented. Only the short prose summary comes from the LLM, and in mock mode that is extractive too.
  * The LLM sees the notes after PII masking (done by the LLM client) and only the client code, never the customer's name.
  * The approved compliance rules are run over the notes; hits are shown to the advisor as potential risks, not findings.
  * The result is a DRAFT for the advisor to edit and approve. Approval files it to the customer's interaction history;
    nothing is ever sent to the customer.
"""
from __future__ import annotations

import re

from call_monitoring.pipeline import Segment, run_rules

MIN_NOTES, MAX_NOTES = 20, 8000
CHANNELS = ("meeting", "call", "email", "chat")

_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")
_ACTION = re.compile(
    r"\b(will|shall|going to|follow[- ]?up|send|share|call (?:him|her|them|back)|check in|schedule|arrange|book|"
    r"needs? to|must|agreed to|promised to|by (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|"
    r"next week|end of (?:the )?(?:day|week|month)))\b", re.I)
_CONCERN = re.compile(
    r"\b(concern(?:ed|s)?|worr(?:y|ied|ies)|unhappy|complain(?:ed|t|ts)?|loss(?:es)?|lost|confus(?:ed|ing)|not sure|"
    r"unsure|problem|issue|delay(?:ed)?|fees?|charges?|disappoint(?:ed|ing)|frustrat(?:ed|ing)|angry|upset)\b", re.I)

SYSTEM = ("You summarise an advisor's meeting notes for the customer record. Use ONLY facts stated in the notes. "
          "Do not add advice, name specific securities, or make any claim about returns. Write 3-4 plain sentences.")


def sentences(notes: str) -> list[str]:
    out, seen = [], set()
    for part in _SPLIT.split(notes):
        s = _BULLET.sub("", part).strip()
        if len(s) >= 8 and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s[:300])
    return out


def extract_structure(notes: str) -> dict:
    sents = sentences(notes)
    return {"key_points": sents[:5],
            "action_items": [s for s in sents if _ACTION.search(s)][:8],
            "concerns": [s for s in sents if _CONCERN.search(s)][:6]}


def compliance_flags(notes: str, rules: list[dict]) -> list[dict]:
    """Run the approved rules over each line of the notes (treated as advisor statements)."""
    segs = [Segment(i, "Advisor", float(i), line.strip()) for i, line in enumerate(notes.splitlines()) if line.strip()]
    return [{"rule_code": h["rule_code"], "category": h["category"], "severity": h["severity"], "excerpt": h["excerpt"],
             "explanation": h["explanation"]} for h in run_rules(segs, rules)]


def format_record(summary: str, st: dict, flags: list[dict]) -> str:
    def block(title: str, items: list[str]) -> str:
        return f"{title}:\n" + ("\n".join(f"- {i}" for i in items) if items else "- none identified in the notes")
    parts = [f"Summary: {summary}", block("Key points", st["key_points"]), block("Possible action items (extracted - verify)", st["action_items"]),
             block("Customer concerns mentioned", st["concerns"])]
    if flags:
        parts.append(block("Potential compliance flags in the notes (for review, not findings)",
                           [f"{f['category']} ({f['severity']}): \"{f['excerpt']}\"" for f in flags]))
    return "\n\n".join(parts)


def summarise_meeting(llm, notes: str, client_code: str, rules: list[dict], user_id: int | None = None) -> dict:
    st = extract_structure(notes)
    sents = sentences(notes)
    res = llm.complete(module="advisor_assistant", system=SYSTEM, prompt=f"Client {client_code}. Notes:\n{notes}",
                       mock=lambda: "[MOCK SUMMARY] " + " ".join(sents[:2]), user_id=user_id)
    flags = compliance_flags(notes, rules)
    return {"summary": res.text, "structured": st, "flags": flags, "content": format_record(res.text, st, flags),
            "is_mock": res.is_mock, "output_blocked": res.blocked,
            "status": "draft - advisor review and approval required before it is filed"}
