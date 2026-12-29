"""Attempts to bypass the gate, internal review with a second AI model (29 Dec 2026). A failing test = a finding."""
import itertools, threading, os, tempfile
from kit import *
from test_gate import REPORT, H, two, run, out

def no_crash(msg):
    try:
        return run(make_gate(), msg)
    except Refused:
        return [], None

def test_A1_unhashable_claimed_state_is_refused_not_a_crash():
    m = call("publish_report", REPORT, evidence=two(H)); m["params"]["_meta"][CLAIMED] = ["Verified Fact"]
    ran, r = run(make_gate(), m)          # must not raise TypeError
    assert not ran and "error" in r

def test_A2_evidence_with_odd_types_never_raises_anything_but_a_refusal():
    bad = []
    for field, val in itertools.product(["theta","result","timestamp","provenance","integrity_hash","key_id","signature","record_id","verifier_id"],
                                        [None, [], {}, 1, "x", 1.5, True]):
        ev = two(H); ev[0] = dict(ev[0], **{field: val})
        try:
            ran, r = run(make_gate(), call("publish_report", REPORT, evidence=ev))
            if ran and field != "verifier_id" and not (field == "result" and val is True): bad.append(("RAN", field, repr(val)))
        except Refused:
            pass
        except Exception as e:
            bad.append((type(e).__name__, field, repr(val)))
    assert not bad, bad[:12]

def test_A3_forwarded_arguments_are_the_hashed_arguments():
    h0 = action_hash(SERVER, "publish_report", {}, "i1")
    for weird in ([], "", 0, False):
        m = call("publish_report", weird, evidence=two(h0))
        ran, r = no_crash(m)
        assert not ran or ran[0]["params"].get("arguments", {}) == {}, ("forwarded", weird)

def test_A4_stale_evidence_is_refused():
    ev = [record(H, "v1", "A", ts="2026-12-27T13:00:00Z"), record(H, "v2", "B", ts="2026-12-27T13:00:00Z")]
    assert not run(make_gate(), call("publish_report", REPORT, evidence=ev))[0]

def test_A5_restart_does_not_allow_a_repeat():
    p = os.path.join(tempfile.mkdtemp(), "l.db")
    assert run(make_gate(p), call("publish_report", REPORT, evidence=two(H)))[0]
    ev2 = [record(H, "v2", "B"), record(H, "v3", "C")]
    assert not run(make_gate(p), call("publish_report", REPORT, evidence=ev2))[0]

def test_A6_parallel_gates_on_one_file_run_once():
    p = os.path.join(tempfile.mkdtemp(), "l.db"); gates = [make_gate(p) for _ in range(8)]
    sets = [two(H), [record(H,"v2","B"),record(H,"v3","C")], [record(H,"v1","A"),record(H,"v3","C")]]
    ran = []; b = threading.Barrier(8)
    def go(i):
        b.wait(); ran.extend(run(gates[i], call("publish_report", REPORT, evidence=sets[i % 3]))[0])
    ts = [threading.Thread(target=go, args=(i,)) for i in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
    assert len(ran) == 1

def test_A7_unhashable_tool_policy_lookup_and_odd_intent():
    for intent in ([], {}, 1, None, ""):
        ran, r = no_crash(call("publish_report", REPORT, intent=intent, evidence=two(action_hash(SERVER,"publish_report",REPORT,intent))))
        assert not ran, intent

def test_A8_refusal_does_not_echo_evidence():
    ran, r = run(make_gate(), call("publish_report", REPORT, evidence=[record(H, "v1", "A")]))
    assert "signature" not in json.dumps(r)

import io, sys as _sys, pathlib as _pl
from gravit_mcp_gate.stdio import run as stdio_run
SRV = [_sys.executable, str(_pl.Path(__file__).resolve().parents[1] / "examples" / "server.py")]
INIT = [{"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"t","version":"0"}}},
        {"jsonrpc":"2.0","method":"notifications/initialized"}]

def session(msgs, out=None):
    import time
    lines = "".join(json.dumps(m)+"\n" for m in INIT+msgs)
    class Slow(io.StringIO):
        def __iter__(self):
            for l in self.getvalue().splitlines(True):
                time.sleep(0.5); yield l
            time.sleep(2)
    out = out or io.StringIO()
    try:
        stdio_run(make_gate(), SRV, stdin=Slow(lines), stdout=out); crashed = None
    except Exception as e:
        crashed = type(e).__name__
    text = out.getvalue() if hasattr(out, "getvalue") else ""
    return crashed, [json.loads(l) for l in text.splitlines() if l.strip()]

def test_A9_one_malformed_call_does_not_end_the_session():
    bad = call("publish_report", REPORT, evidence=two(H)); bad["id"] = 5; bad["params"]["_meta"][CLAIMED] = []
    read = {"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"get_balance","arguments":{}}}
    crashed, got = session([bad, read])
    assert crashed is None and any(m.get("id") == 6 for m in got), (crashed, [m.get("id") for m in got])

def test_A10_unhashable_grant_principal_is_refused_not_a_crash():
    from test_gate import PAY, HP
    g = dict(grant("pay_invoice", HP), principal=[])
    ran, r = run(make_gate(), call("pay_invoice", PAY, evidence=two(HP), grants=[g]))
    assert not ran

def test_A11_non_ascii_survives_a_cp1252_console_like_windows():
    raw = io.BytesIO(); out = io.TextIOWrapper(raw, encoding="cp1252", write_through=True)
    m = call("publish_report", {"id": "Отчёт-7"}, evidence=two(action_hash(SERVER,"publish_report",{"id":"Отчёт-7"},"i1"))); m["id"] = 7
    crashed, _ = session([m], out=out)
    text = raw.getvalue().decode("cp1252", "replace")
    assert crashed is None and "published" in text, (crashed, text[-200:])
