"""Attempts on the 0.2.1 fix (29 Dec 2026, internal review with a second AI model)."""
from kit import *
from test_bound_request import msg, ran, REPORT, H


def test_R1_only_jsonrpc_members_reach_the_server():
    for k, v in (("arguments", {"id": "R-8"}), ("_meta", {"x": 1}), ("result", {})):
        m = msg(); m[k] = v
        assert not ran(m), k
    assert ran(msg())  # the plain call still runs


def test_R2_method_spelling_variants_are_not_tools_call():
    for method in ("tools/call ", "Tools/call", "tools/call\u0000"):
        m = msg(); m["method"] = method
        out = []
        make_gate().handle(m, lambda x: out.append(x) or {})
        assert not out or out[0]["method"] != "tools/call", method


def test_R3_unhashable_name_or_nested_odd_meta_is_refused():
    for meta in ([], "x", 1):
        m = msg(); m["params"]["_meta"] = meta
        assert not ran(m), meta


def test_R4_a_permitted_call_is_forwarded_exactly_once():
    m = msg(); out = []
    g = make_gate(); g.handle(m, lambda x: out.append(x) or {}); g.handle(msg(), lambda x: out.append(x) or {})
    assert len(out) == 1
