# Gravit MCP Gate

An MCP tool call runs only if independent, signed and fresh evidence supports it.

```
MCP client ──tools/call──> Gravit MCP Gate ──allowed calls only──> MCP server
                             │
                             ├─ gravit-verifier   what may the claim be called? (GEVP)
                             ├─ capability-gate   is this exact call permitted? (HP-0001)
                             └─ differential      claimed state minus supported state
```

The adapter adds no decision rule of its own. It binds evidence to the exact call, applies freshness,
and lets one action run once.

## Differential

`Verified Fact` 3, `Probabilistic Assessment` 2, `Speculative Claim` 1, nothing 0.
Differential = claimed rank minus supported rank, never below 0. It is an ordinal step count. It is not a
probability, does not measure what a model believes, and does not say that a claim is true.

The gap permits nothing: an agent can claim less and bring it to 0. What decides is the shortfall, the required
rank minus the supported rank. Where evidence decides, Capability Gate requires `Verified Fact`.

## What a refusal says

Since 0.3.0 a refusal names what is missing, in the text and in `foundation.gon/outcome` under `missing`:

| `code` | Meaning | Does more evidence help? |
|---|---|---|
| `no_evidence` | no Record was sent | yes |
| `independent_sources` | fewer than two independent sources (`have`, `need`) | yes, from another operator and origin |
| `weak_support` | too few of the sources report high confidence | only confident ones |
| `no_verdict` | Records signed without a result | yes, with a result |
| `record_not_counted` | unsigned, wrong signature, unknown or revoked key, malformed (`reason`) | yes, valid ones |
| `not_fresh` | a Record is too old, or its time is invalid | replace it |
| `different_content` | Records with different `integrity_hash` | replace them |
| `contradicted` | a source reports false | no, resolve the contradiction |
| `human_grant` | a signed human grant is needed | no |
| `no_intent`, `already_used` | intent missing, or the action already ran | new intent, new evidence |
| `tool_forbidden`, `tool_not_listed`, `tool_not_classified` | the owner's policy | no |
| `other` | see the journal | |

The list explains a decision already taken. It adds no rule and cannot permit a call. The texts are fixed; strings
sent by the agent appear only under `records`, at most 20 of them and each cut to 200 characters.

## Request metadata

| `_meta` key | Content |
|---|---|
| `foundation.gon/intent` | identifier of this wanted action; required for every tool that is not a plain read |
| `foundation.gon/evidence` | GEVP Records, signed over `artifact_id = "mcp-action:" + action_hash` |
| `foundation.gon/grants` | signed human grants for this action |
| `foundation.gon/claimed` | claimed state, default `Verified Fact` |

These keys are removed before the call reaches the server. Of the other `_meta` keys, only protocol keys are
forwarded: `io.modelcontextprotocol/*`, `progressToken`, `traceparent`, `tracestate`, `baggage`. A refusal is a tool result with `isError: true` and
`foundation.gon/outcome`, so the agent can read what is missing. These names are not an MCP extension.

## Try it

```bash
git clone --branch v0.12.0 https://github.com/gon-foundation/verifier
git clone --branch v0.4.1 https://github.com/gon-foundation/capability-gate
git clone https://github.com/gon-foundation/gravit-mcp-gate
pip install -e verifier -e capability-gate -e gravit-mcp-gate pytest "mcp==2.3.0"
export GRAVIT_VERIFIER=$PWD/verifier
cd gravit-mcp-gate && pytest -q tests && python examples/demo.py
```

## Finding while building this

`decision_id` depends on the Records given. With three valid Records, the subsets {1, 2} and {2, 3} give two
decisions with different ids for the same action. Capability Gate v0.3 marked the decision as used, not the action,
so it permitted the action twice
([GHSA-44gc-m3wj-9grc](https://github.com/gon-foundation/capability-gate/security/advisories/GHSA-44gc-m3wj-9grc)). Gate v0.4 claims the action too, in one atomic step, and this adapter requires it.
Test: `test_repeat_with_other_evidence_is_refused_by_the_gate_and_by_the_adapter`.

## Review before release

An internal review with a second AI model on 29 December 2026 tried to bypass the gate; `tests/test_attack.py`
keeps every attempt. (Release 0.2.0 called it independent; it was not, since both models work for the Foundation.)
A second internal review found that fields outside the action hash were forwarded; 0.2.1 refuses them
(`tests/test_bound_request.py`, `tests/test_review_021.py`).
Held: evidence moved to another call, stale evidence, a repeat with other evidence, a repeat after restart,
eight parallel gates on one ledger file, odd types in every signed field. Fixed before release:

- `arguments` that are present but not an object (`[]`, `""`, `0`, `false`) were hashed as `{}` and forwarded
  unchanged. They are refused now, and the forwarded call carries exactly the hashed arguments.
- A claimed state or a signer that is not a string raised `TypeError` and ended the stdio session. It is
  refused now (Capability Gate v0.4.1 for signers), and any unexpected error refuses only that call.
- `stdio.py` wrote in the console encoding, so on Windows an answer with non-ASCII text was lost after the tool
  had run. The wire is now UTF-8 with ASCII escapes and `\n` line ends; CI runs on Windows too.

## Limits

- Draft v0.3.0, not externally reviewed. The tests and demo use public TEST keys.
- Checked over stdio with the official Python SDK 2.3.0, on Linux and Windows in CI. There is no HTTP server here; `check()` accepts the
  headers so that an HTTP gateway can call it, and only that function is tested.
- A `tools/call` with fields other than `name`, `arguments` and `_meta`, or with members other than `jsonrpc`, `id`,
  `method` and `params`, is refused, because the evidence does not cover them.
  Tools that ask for input during a call (`inputResponses`, `requestState`) are therefore not supported yet.
- Only `tools/call` is gated. Resources and prompts pass through.
- The demo decision key lives in the gate process. In production it belongs in a separate service.
- The journal is in memory. The ledger is a SQLite file, so it protects gates that share that file.
- A permitted action whose tool then fails stays reserved: its outcome is unknown and a retry needs a new intent.
- One registered operator that reports `false` blocks an action. That is intended and can be abused to block.
- Independence rests on the registry. Colluding operators are not detected.

Apache-2.0
