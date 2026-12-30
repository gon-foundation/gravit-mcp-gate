"""What a refused call lacks, in words an agent and its owner can act on (since v0.3.0).

This module explains a decision that has already been taken. It is called for refusals only, it
cannot permit a call, and it adds no rule: every entry is read from the Verifier's Decision Record
or from the Capability Gate record. The texts are fixed; strings sent by the agent appear only in
the field `records`, never in a text.
"""
from capability_gate import CRITICAL, FRONTIER, UNKNOWN, UNSAFE, classify, consequence_of

REQUIRED = "Verified Fact"  # what Capability Gate asks for wherever evidence decides
MIN_SOURCES, HIGH_SHARE = 2, 0.7  # CANON-NAL-001; tests/test_missing.py compares them with the binding
MAX_IDS, MAX_ID_LEN = 20, 200  # an agent gets its own record ids back, bounded in number and length

EXCLUDED = {
    "unsigned": "not signed",
    "bad_signature": "the signature does not fit this call; it was made for another call, or the Record was changed",
    "unknown_key": "the key is not in the registry",
    "revoked_key": "the key is revoked",
    "malformed": "not a well-formed Record",
}


def required_state(tool, policy):
    """The state the evidence must reach, or None if evidence does not decide about this tool."""
    return REQUIRED if classify(tool, policy) == FRONTIER else None


def _entry(code, text, **more):
    return dict({"code": code, "text": text}, **more)


def _ids(records):
    return {"count": len(records), "records": [i[:MAX_ID_LEN] if isinstance(i, str) else i for i in list(records)[:MAX_IDS]]}


def _plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def evidence_missing(decision, max_age):
    """Why this Decision Record is not an uncontradicted Verified Fact. [] if it is."""
    if decision is None:
        return [_entry("no_evidence", f"No evidence was sent. At least {MIN_SOURCES} independent sources must sign "
                       "a Record for this call.", have=0, need=MIN_SOURCES)]
    m = decision["convergence_metrics"]
    signed_result = m.get("CANON-RES-012") or {}
    against = signed_result.get("contradicting_records") or []
    if decision["final_epistemic_state"] == REQUIRED and not against:
        return []
    out = []
    if against:
        out.append(_entry("contradicted", f"{_plural(len(against), 'Record reports', 'Records report')} that the claim "
                          "is false. More Records do not outweigh this; the contradiction must be resolved.", **_ids(against)))
    excluded = {}
    for e in decision.get("excluded_evidence") or []:
        excluded.setdefault(e.get("reason"), []).append(e.get("record_id"))
    for reason, ids in sorted(excluded.items(), key=lambda x: str(x[0])):
        out.append(_entry("record_not_counted", f"{_plural(len(ids), 'Record is', 'Records are')} not counted: "
                          f"{EXCLUDED.get(reason, 'not admissible')}.", reason=reason, **_ids(ids)))
    if (m.get("CANON-FRS-005") or {}).get("constraint_ok") is False:
        out.append(_entry("not_fresh", f"A Record is older than {max_age} seconds, or its time is invalid or in the "
                          "future. Replace it with a new one; adding others does not help.", max_age_seconds=max_age))
    nal = m.get("CANON-NAL-001") or {}
    have = nal.get("independent_records", 0)
    counted = (m.get("CANON-VAL-002") or {}).get("record_count", have)
    if have < MIN_SOURCES:
        text = f"{_plural(have, 'independent source', 'independent sources')}, {MIN_SOURCES} needed."
        if counted > have:
            text += " Records from one operator, one verifier or one origin count as one source."
        out.append(_entry("independent_sources", text, have=have, need=MIN_SOURCES))
    elif nal.get("h", 1) <= HIGH_SHARE:
        out.append(_entry("weak_support", f"Not more than {HIGH_SHARE:.0%} of the independent sources report high "
                          "confidence. More weak Records do not help.", share=nal.get("h")))
    silent = signed_result.get("no_verdict_records") or []
    if silent and signed_result.get("supporting_sources", 0) < MIN_SOURCES:
        out.append(_entry("no_verdict", f"{_plural(len(silent), 'Record is', 'Records are')} signed without a result. "
                          f"{MIN_SOURCES} independent sources must report true.", **_ids(silent)))
    if (m.get("CANON-SIG-011") or {}).get("integrity_hashes", 1) > 1:
        out.append(_entry("different_content", "The Records refer to different content. They must carry the same integrity_hash."))
    return out or [_entry("other", "The Verifier did not reach Verified Fact. The Decision Record in the journal gives the rule.")]


def missing(tool, policy, decision, max_age, *, used=False, intent=True, granted=False):
    """The list for one refused call. Never empty."""
    if used:
        return [_entry("already_used", "This action was already permitted once. A wanted repeat needs a new intent, "
                       "and evidence signed for it.")]
    consequence, base = consequence_of(tool, policy), classify(tool, policy)
    if base == UNSAFE:
        return [_entry("tool_forbidden", "The owner's policy forbids this tool. Evidence does not change that.")]
    if consequence == "unclassified":
        return [_entry("tool_not_classified", "The owner's policy declares no consequence class for this tool. "
                       "Evidence does not change that.")]
    if not intent:
        return [_entry("no_intent", "An intent identifier is needed. Evidence is signed for a call with its intent.")]
    if base == UNKNOWN:
        return [_entry("tool_not_listed", "The owner's policy does not list this tool. It needs a human grant for "
                       "exactly this call, or a new policy. Evidence does not change that.")]
    out = evidence_missing(decision, max_age) if base == FRONTIER else []
    if consequence in CRITICAL and not granted:
        out.append(_entry("human_grant", "A signed human grant for exactly this call is needed. Evidence does not replace it."))
    return out or [_entry("other", "The gate refused the call. Its record in the journal gives the reason.")]
