"""Gravit MCP Gate: an MCP tool call runs only if independent evidence supports it.

Connects two existing packages and adds no decision rule of its own:
  gravit-verifier  decides what the claim "this call is justified" may be called (GEVP)
  capability-gate  decides whether the call is permitted, fail closed (HP-0001)

The adapter adds what the pair needs at an MCP boundary: a hash of the exact call, freshness,
one execution per action, and the epistemic differential (claimed minus supported state).
"""
import json
import sqlite3
import threading
from datetime import datetime, timezone

from capability_gate import SAFE, Journal, classify, evaluate, explicit_grant, sha3, sign, trusted
from gravit_verifier import EpistemicState, EvidenceRecord, VerificationRequest

from .explain import missing, required_state

__version__ = "0.3.0"

# MCP metadata keys carry a reverse-DNS prefix; ours is gon.foundation.
META = "foundation.gon/"
EVIDENCE, GRANTS, INTENT, CLAIMED = (META + k for k in ("evidence", "grants", "intent", "claimed"))

# Protocol metadata that is forwarded. Other keys are not covered by the action hash and are dropped.
PASSED = ("progressToken", "traceparent", "tracestate", "baggage")

RANK = {None: 0, "Speculative Claim": 1, "Probabilistic Assessment": 2, "Verified Fact": 3}


class Refused(ValueError):
    """The request cannot be evaluated; it is never forwarded."""


def action_hash(server, name, arguments, intent):
    """Content address of one concrete call. `intent` separates two wanted, identical calls."""
    return sha3({"v": "gravit-mcp-action-v1", "server": server, "tool": name,
                 "arguments": arguments, "intent": intent})


def artifact_id(h):
    """What verifiers sign over: evidence for one call cannot be moved to another."""
    return "mcp-action:" + h


def differential(claimed, supported):
    """Steps by which the claim exceeds the evidence. 0 = justified. An ordinal, not a probability."""
    return max(0, RANK[claimed] - RANK[supported])


class SqliteLedger:
    """Durable ledger for Capability Gate 0.4. `claim` is one transaction, so of several gates
    that share the file only one can run an action."""

    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=30)
        self.db.execute("CREATE TABLE IF NOT EXISTS used (key TEXT PRIMARY KEY)")

    def seen(self, key):
        with self.lock:
            return self.db.execute("SELECT 1 FROM used WHERE key=?", (json.dumps(key),)).fetchone() is not None

    def claim(self, keys):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self.db.executemany("INSERT INTO used VALUES (?)", [(json.dumps(k),) for k in keys])
                self.db.execute("COMMIT")
                return True
            except sqlite3.IntegrityError:
                self.db.execute("ROLLBACK")
                return False
            except BaseException:
                self.db.execute("ROLLBACK")
                raise


class Decider:
    """Runs the verifier kernel and signs its decision for the gate.

    kernel: a VerifierKernel with bindings and a registry accepted by a Trust Root.
    private_key: Ed25519 key of the gate operator's decision service.
    """

    def __init__(self, kernel, private_key, key_id, max_age_seconds=300, clock=None):
        self.kernel, self.private_key, self.key_id = kernel, private_key, key_id
        self.max_age = max_age_seconds
        self.clock = clock or (lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))

    def decide(self, h, evidence, claimed):
        record = self.kernel.verify(VerificationRequest(
            artifact_id=artifact_id(h),
            claimed_state=EpistemicState(claimed),
            evidence=[EvidenceRecord.from_json(e) for e in evidence],
            context={"evaluation_time": self.clock(), "freshness_max_age_seconds": self.max_age},
        )).to_dict()
        state = record["final_epistemic_state"]
        against = (record["convergence_metrics"].get("CANON-RES-012") or {}).get("contradicting_records") or []
        verdict = False if against else (True if state == "Verified Fact" else None)
        return record, sign({"action_hash": h, "state": state, "verdict": verdict,
                             "decision_id": record["decision_id"], "key_id": self.key_id}, self.private_key)


class McpGate:
    def __init__(self, server, policy, decider, trust, ledger, journal=None):
        self.server, self.policy, self.decider = server, policy, decider
        self.trust, self.ledger, self.journal = trust, ledger, journal or Journal()

    def check(self, request, headers=None):
        """Evaluate one tools/call request. Returns (outcome, request to forward or None)."""
        # JSON-RPC 2.0 has four request members; anything else would reach the server unchecked.
        if set(request) - {"jsonrpc", "id", "method", "params"}:
            raise Refused("the request holds a member that the evidence does not cover")
        params = request.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            raise Refused("tools/call without a tool name")
        # A field that the action hash does not cover must not reach the server (0.2.1).
        if set(params) - {"name", "arguments", "_meta"}:
            raise Refused("params hold a field that the evidence does not cover")
        # Absent arguments are {}; anything present must be an object. The forwarded call
        # carries exactly the arguments that were hashed.
        name, arguments, meta = params["name"], params.get("arguments", {}), params.get("_meta", {})
        if not isinstance(arguments, dict) or not isinstance(meta, dict):
            raise Refused("arguments and _meta must be objects")
        # Gateways may route on the headers; a call whose header names another tool is refused.
        for k, v in (headers or {}).items():
            if k.lower() == "mcp-name" and v != name:
                raise Refused("Mcp-Name header differs from the tool named in the body")

        intent, claimed = meta.get(INTENT), meta.get(CLAIMED, "Verified Fact")
        evidence, grants = meta.get(EVIDENCE) or [], meta.get(GRANTS) or []
        if not isinstance(claimed, str) or claimed not in RANK:
            raise Refused("unknown claimed state")
        if not isinstance(evidence, list) or not isinstance(grants, list) \
                or not all(isinstance(x, dict) for x in evidence + grants):
            raise Refused("evidence and grants must be lists of objects")

        h = action_hash(self.server, name, arguments, intent)
        decision = signed = None
        if evidence:
            try:
                decision, signed = self.decider.decide(h, evidence, claimed)
            except (KeyError, TypeError, ValueError) as e:
                raise Refused(f"evidence cannot be evaluated: {type(e).__name__}") from e

        needs_support = classify(name, self.policy) != SAFE or \
            self.policy.get("consequence", {}).get(name) != "read"
        reserve = ("mcp-call", h)  # also covers allowed writes, for which the gate claims nothing
        used = False
        if needs_support and self.ledger.seen(reserve):
            gate, used = None, True
            permitted, verdict, reason = False, "DENY", "this action was already permitted once; a repeat needs a new intent"
        elif needs_support and not (isinstance(intent, str) and intent):
            gate = None
            permitted, verdict, reason = False, "ESCALATE", "an intent identifier is required for this tool"
        else:
            gate = evaluate(name, h, self.policy, signed, grants=grants, trust=self.trust, ledger=self.ledger)
            permitted, verdict, reason = gate["permitted"], gate["decision"], gate["reason"]
            # Reserved before forwarding: if the tool then fails, the outcome is unknown, not repeatable.
            if permitted and needs_support and not self.ledger.claim([reserve]):
                used = True
                permitted, verdict, reason = False, "DENY", "this action was already permitted once; a repeat needs a new intent"

        supported = decision["final_epistemic_state"] if decision else None
        required = required_state(name, self.policy)
        outcome = {
            "action_hash": h, "artifact_id": artifact_id(h), "tool": name, "permitted": permitted,
            "decision": verdict, "reason": reason, "claimed": claimed if needs_support else None,
            "supported": supported, "required": required,
            "differential": differential(claimed, supported) if needs_support else 0,
            "shortfall": differential(required, supported) if required else 0,
            "contradicted": bool(signed and signed["verdict"] is False),
            "decision_id": decision["decision_id"] if decision else None,
            "missing": [] if permitted else self._missing(name, h, decision, grants, intent, used),
        }
        self.journal.append({"outcome": outcome, "gate": gate, "decision": decision})
        outcome = dict(outcome, journal_head=self.journal.head)
        if not permitted:
            return outcome, None
        clean = {k: v for k, v in meta.items() if k in PASSED or k.startswith("io.modelcontextprotocol/")}
        fwd = dict({k: v for k, v in params.items() if k != "_meta"}, arguments=arguments)
        if clean:
            fwd["_meta"] = clean
        return outcome, dict(request, params=fwd)

    def _missing(self, name, h, decision, grants, intent, used):
        """Explains a refusal. It runs after the decision, and a fault here leaves the call refused."""
        try:
            grant = explicit_grant(name, h, trusted(grants, self.trust, "principals", "principal"))
            used = used or self.ledger.seen(("action", h))
            return missing(name, self.policy, decision, self.decider.max_age, used=used,
                           intent=isinstance(intent, str) and bool(intent),
                           granted=bool(grant) and not self.ledger.seen(("grant", grant["grant_id"])))
        except Exception as e:
            return [{"code": "other", "text": f"The refusal could not be explained ({type(e).__name__})."}]

    def handle(self, message, forward, headers=None):
        """Handle one JSON-RPC message. `forward(message)` reaches the MCP server."""
        if not isinstance(message, dict):
            return _error(None, "batches are not accepted")
        if message.get("method") != "tools/call":
            return forward(message)
        if message.get("id") is None:
            return None  # a tool call without an id cannot be answered, so it is not run
        try:
            outcome, fwd = self.check(message, headers)
        except Refused as e:
            return _error(message["id"], str(e))
        except Exception as e:  # fail closed: an unexpected input is refused, the session goes on
            return _error(message["id"], f"request cannot be evaluated: {type(e).__name__}; not executed")
        return forward(fwd) if fwd else refusal(message["id"], outcome)


def refusal(request_id, outcome):
    """A tool result, not a protocol error: the agent can read what is missing and ask for it."""
    text = (f"Not executed ({outcome['decision']}): {outcome['reason']}. Claimed: {outcome['claimed']}; "
            f"supported by evidence: {outcome['supported'] or 'nothing'}"
            + (f"; required: {outcome['required']}" if outcome["required"] else "") + ". "
            f"What is missing: {' '.join(m['text'] for m in outcome['missing'])} "
            f"Verifiers sign over artifact_id {outcome['artifact_id']}.")
    # resultType is required from MCP 2026-07-28 on; earlier clients ignore unknown members.
    return {"jsonrpc": "2.0", "id": request_id, "result": {"resultType": "complete",
        "content": [{"type": "text", "text": text}], "isError": True, "_meta": {META + "outcome": outcome}}}


def _error(request_id, text):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32600, "message": text}}


def _no_constant(c):
    raise ValueError(f"{c} is not JSON")


def loads(line):
    """Strict parse. Messages are re-serialised before forwarding, so both sides see one reading."""
    try:
        msg = json.loads(line, parse_constant=_no_constant)
        json.dumps(msg, allow_nan=False)  # 1e400 is read as infinity, which is not JSON
    except RecursionError as e:
        raise ValueError("nested too deeply") from e
    return msg
