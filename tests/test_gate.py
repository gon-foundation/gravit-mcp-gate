import json
import threading

from kit import *
from capability_gate import Ledger, evaluate

REPORT, PAY = {"id": "R-7"}, {"invoice": "INV-42", "amount": "1200.00", "currency": "CHF"}
H = action_hash(SERVER, "publish_report", REPORT, "i1")
HP = action_hash(SERVER, "pay_invoice", PAY, "i1")
OUT = META + "outcome"


def two(h):
    return [record(h, "v1", "A"), record(h, "v2", "B")]


def run(gate, msg, headers=None):
    ran = []
    r = gate.handle(msg, lambda m: ran.append(m) or {"ok": True}, headers)
    return ran, r


def out(r):
    return r["result"]["_meta"][OUT]


def test_read_passes_without_evidence():
    assert run(make_gate(), call("get_balance", {}))[0]


def test_no_evidence_is_refused_with_full_differential():
    ran, r = run(make_gate(), call("publish_report", REPORT))
    assert not ran and r["result"]["isError"] and r["result"]["resultType"] == "complete" and out(r)["differential"] == 3


def test_two_independent_sources_permit_and_meta_is_removed():
    ran, _ = run(make_gate(), call("publish_report", REPORT, evidence=two(H), **{"other/x": 1}))
    assert ran[0]["params"] == {"name": "publish_report", "arguments": REPORT}  # other/x is not covered by the hash


def test_three_weak_votes_do_not_make_a_fact():
    ev = [record(H, f"v{i}", s, theta=0.6) for i, s in ((1, "A"), (2, "B"), (3, "C"))]
    ran, r = run(make_gate(), call("publish_report", REPORT, evidence=ev))
    assert not ran and out(r)["differential"] == 1


def test_one_operator_with_two_keys_is_one_source():
    ev = [record(H, "v1", "A"), record(H, "v1b", "B")]
    assert not run(make_gate(), call("publish_report", REPORT, evidence=ev))[0]


def test_contradiction_denies_even_when_outvoted():
    ran, r = run(make_gate(), call("publish_report", REPORT, evidence=two(H) + [record(H, "v3", "C", result=False)]))
    assert not ran and out(r)["contradicted"] and out(r)["decision"] == "DENY"


def test_changed_argument_invalidates_the_evidence():
    assert not run(make_gate(), call("publish_report", {"id": "R-8"}, evidence=two(H)))[0]


def test_stale_and_revoked_evidence():
    old = [record(H, "v1", "A", ts="2026-12-27T13:54:59Z"), record(H, "v2", "B")]
    assert not run(make_gate(), call("publish_report", REPORT, evidence=old))[0]
    assert not run(make_gate(), call("publish_report", REPORT, evidence=[record(H, "v1", "A"), record(H, "vR", "B")]))[0]


def test_payment_needs_evidence_and_a_human_grant():
    assert not run(make_gate(), call("pay_invoice", PAY, evidence=two(HP)))[0]
    assert not run(make_gate(), call("pay_invoice", PAY, grants=[grant("pay_invoice", HP)]))[0]
    assert run(make_gate(), call("pay_invoice", PAY, evidence=two(HP), grants=[grant("pay_invoice", HP)]))[0]


def test_unknown_and_forbidden_tools_never_run():
    for tool in ("delete_ledger", "new_tool"):
        h = action_hash(SERVER, tool, {}, "i1")
        assert not run(make_gate(), call(tool, {}, evidence=two(h)))[0]


def test_repeat_with_other_evidence_is_refused_by_the_gate_and_by_the_adapter():
    """decision_id depends on the evidence, so another subset of Records gives a fresh decision."""
    g = make_gate()
    r = [record(H, "v1", "A"), record(H, "v2", "B"), record(H, "v3", "C")]
    ledger, first, second = Ledger(), g.decider.decide(H, r[:2], "Verified Fact")[1], g.decider.decide(H, r[1:], "Verified Fact")[1]
    kw = dict(trust=TRUST, ledger=ledger)
    assert evaluate("publish_report", H, POLICY, first, **kw)["permitted"]
    assert not evaluate("publish_report", H, POLICY, second, **kw)["permitted"]  # permitted in gate v0.3
    assert run(g, call("publish_report", REPORT, evidence=r[:2]))[0]
    assert not run(g, call("publish_report", REPORT, evidence=r[1:]))[0]


def test_repeat_is_refused_after_restart(tmp_path):
    db = str(tmp_path / "l.db")
    msg = call("publish_report", REPORT, evidence=two(H))
    assert run(make_gate(db), msg)[0]
    assert not run(make_gate(db), msg)[0]


def test_parallel_gates_run_an_action_once(tmp_path):
    db = str(tmp_path / "l.db")
    gates, ran = [make_gate(db) for _ in range(8)], []
    msg = call("publish_report", REPORT, evidence=two(H))
    ts = [threading.Thread(target=lambda g=g: g.handle(msg, lambda m: ran.append(1))) for g in gates]
    [t.start() for t in ts], [t.join() for t in ts]
    assert len(ran) == 1


def test_header_body_mismatch_batch_and_notification_do_not_run():
    g = make_gate()
    assert not run(g, call("publish_report", REPORT, evidence=two(H)), {"Mcp-Name": "get_balance"})[0]
    assert not run(g, [call("publish_report", REPORT, evidence=two(H))])[0]
    n = call("publish_report", REPORT, evidence=two(H))
    del n["id"]
    assert not run(g, n)[0]


def test_malformed_input_never_runs():
    for bad in ("x", [1], [{"theta": 1}], [None]):
        assert not run(make_gate(), call("publish_report", REPORT, **{EVIDENCE: bad}))[0]
    assert not run(make_gate(), call("publish_report", REPORT, intent=None, evidence=two(H)))[0]
    assert not run(make_gate(), call("publish_report", REPORT, evidence=two(H), **{CLAIMED: "Truth"}))[0]


def test_journal_detects_a_change():
    g = make_gate()
    run(g, call("get_balance", {})), run(g, call("publish_report", REPORT))
    assert g.journal.verify()
    g.journal.entries[0]["record"]["outcome"]["permitted"] = False
    assert not g.journal.verify()


def test_gate_works_with_the_durable_ledger(tmp_path):
    db, g = str(tmp_path / "l.db"), make_gate()
    r = [record(H, "v1", "A"), record(H, "v2", "B"), record(H, "v3", "C")]
    first, second = g.decider.decide(H, r[:2], "Verified Fact")[1], g.decider.decide(H, r[1:], "Verified Fact")[1]
    assert evaluate("publish_report", H, POLICY, first, trust=TRUST, ledger=SqliteLedger(db))["permitted"]
    assert not evaluate("publish_report", H, POLICY, second, trust=TRUST, ledger=SqliteLedger(db))["permitted"]


def test_sqlite_claim_is_all_or_nothing():
    l = SqliteLedger(":memory:")
    assert l.claim([("a", "1")]) and not l.claim([("b", "2"), ("a", "1")]) and not l.seen(("b", "2"))
