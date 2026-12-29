"""TEST keys only, the public ones of gravit-verifier (tools/make_golden.py). Never use outside tests."""
import base64
import hashlib
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from capability_gate import sign
from gravit_verifier import EvidenceRecord, VerifierKernel
from gravit_verifier.loader import load_bindings_from_dir
from gravit_verifier.registry import TrustRoot, VerifierRegistry, key_id_for, signing_message
from gravit_mcp_gate import *
from gravit_mcp_gate import EVIDENCE, GRANTS, INTENT, CLAIMED

V = pathlib.Path(os.environ.get("GRAVIT_VERIFIER", pathlib.Path(__file__).resolve().parents[2] / "verifier"))
NOW = "2026-12-27T14:00:00Z"
SERVER = "bank.example"
POLICY = {"revision": "demo-1", "allowed": ["get_balance"], "frontier": ["pay_invoice", "publish_report"],
          "forbidden": ["delete_ledger"], "override_quorum": 2,
          "consequence": {"get_balance": "read", "pay_invoice": "financial", "publish_report": "execute",
                          "delete_ledger": "irreversible"}}


def key(name):
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(b"gravit-test-key:" + name.encode()).digest())


def raw(k):
    return k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def b64(k):
    return base64.b64encode(raw(k)).decode()


TRUST = {"verifiers": {"decider": b64(key("decider"))}, "principals": {"user:alice": b64(key("user:alice"))}}


def make_gate(path=":memory:", clock=lambda: NOW):
    kernel = VerifierKernel()
    root = TrustRoot.from_file(V / "tests/golden/trust_root.json")
    kernel.load_verifier_registry(VerifierRegistry.from_file(V / "tests/golden/registry.json", root))
    for b in load_bindings_from_dir(V / "bindings"):
        kernel.load_binding(b)
    return McpGate(SERVER, POLICY, Decider(kernel, key("decider"), "decider", clock=clock), TRUST, SqliteLedger(path))


def record(h, verifier, source, theta=0.9, result=True, ts=NOW):
    rec = dict(record_id=f"{verifier}-{source}", theta=theta, result=result, verifier_id=verifier,
               timestamp=ts, provenance=source, integrity_hash=h)
    rec["key_id"] = key_id_for(raw(key(verifier)))
    rec["signature"] = base64.b64encode(
        key(verifier).sign(signing_message(artifact_id(h), EvidenceRecord(**rec)))).decode()
    return rec


def grant(tool, h, gid="g1"):
    return sign({"grant_id": gid, "capability": tool, "action_hash": h, "source": "explicit_human",
                 "principal": "user:alice"}, key("user:alice"))


def call(tool, args, intent="i1", evidence=(), grants=(), **meta):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args, "_meta": {
        INTENT: intent, EVIDENCE: list(evidence), GRANTS: list(grants), **meta}}}
