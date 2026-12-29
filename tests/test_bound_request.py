"""What the evidence covers is what runs, and no message ends the session."""
import io
import json
import sys

import pytest

from kit import *
from gravit_mcp_gate import loads
from gravit_mcp_gate.stdio import run as run_stdio

REPORT = {"id": "R-7"}
H = action_hash(SERVER, "publish_report", REPORT, "i1")


def msg():
    return call("publish_report", REPORT, evidence=[record(H, "v1", "A"), record(H, "v2", "B")])


def ran(m):
    out = []
    make_gate().handle(m, lambda x: out.append(x) or {})
    return out


@pytest.mark.parametrize("field,value", [
    ("inputResponses", {"confirm": {"action": "accept", "content": {"id": "R-8"}}}),
    ("requestState", "opaque"), ("task", {"ttl": 1}), ("anything", 1)])
def test_params_outside_the_action_hash_are_refused(field, value):
    m = msg()
    m["params"][field] = value
    assert not ran(m)


def test_only_protocol_metadata_is_forwarded():
    m = msg()
    m["params"]["_meta"].update({"other/override": "R-8", "progressToken": 5,
                                 "io.modelcontextprotocol/protocolVersion": "2026-07-28"})
    assert ran(m)[0]["params"]["_meta"] == {"progressToken": 5, "io.modelcontextprotocol/protocolVersion": "2026-07-28"}


BAD = ['{"id":1,"method":"tools/call","params":{"name":"get_balance","arguments":{"x":"\\ud800"}}}',
       '{"id":1,"method":"tools/call","params":{"name":"get_balance","arguments":{"x":1e400}}}',
       "[" * 200000]


@pytest.mark.parametrize("line", BAD, ids=["surrogate", "infinite", "nesting"])
def test_a_bad_message_is_answered_and_the_session_goes_on(line):
    echo = [sys.executable, "-u", "-c", "import sys\nfor l in sys.stdin: print(l, end='', flush=True)"]
    out = io.StringIO()
    run_stdio(make_gate(), echo, stdin=io.StringIO(line + '\n{"id":2,"method":"ping"}\n'), stdout=out)
    answers = [json.loads(l) for l in out.getvalue().splitlines()]
    assert any("error" in a for a in answers) and any(a.get("id") == 2 for a in answers)
    assert not any(a.get("method") == "tools/call" for a in answers)
