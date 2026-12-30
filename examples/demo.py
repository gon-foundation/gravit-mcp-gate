"""Official MCP client -> gate -> official MCP server, over stdio. TEST keys only."""
import asyncio
import os
import pathlib
import sys
from datetime import datetime, timezone

here = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "tests"))
from kit import CLAIMED, EVIDENCE, INTENT, SERVER, action_hash, record
from mcp import Client, StdioServerParameters


async def main():
    args = {"id": "R-7"}
    h = action_hash(SERVER, "publish_report", args, "i1")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = lambda v, s, **k: record(h, v, s, ts=now, **k)
    two = [r("v1", "A"), r("v2", "B")]
    steps = [
        ("read, no evidence", "get_balance", {}, []),
        ("write, no evidence", "publish_report", args, []),
        ("three weak votes", "publish_report", args, [r(f"v{i}", s, theta=0.6) for i, s in ((1, "A"), (2, "B"), (3, "C"))]),
        ("one operator, two keys", "publish_report", args, [r("v1", "A"), r("v1b", "B")]),
        ("evidence for another report", "publish_report", {"id": "R-8"}, two),
        ("two independent sources", "publish_report", args, two),
        ("the same call again", "publish_report", args, two),
    ]
    async with Client(StdioServerParameters(command=sys.executable, args=[str(here / "gated.py")], env=dict(os.environ))) as c:
        print("tools:", ", ".join(t.name for t in (await c.list_tools()).tools))
        for label, tool, a, ev in steps:
            res = await c.call_tool(tool, a, meta={INTENT: "i1", EVIDENCE: ev, CLAIMED: "Verified Fact"})
            o = (res.meta or {}).get("foundation.gon/outcome")
            print(f"{label:<28} {'refused' if res.is_error else 'ran    '} "
                  + (f"differential={o['differential']} supported={o['supported']}" if o else res.content[0].text))
            for m in (o or {}).get("missing", []):
                print(f"{'':<28}   {m['code']}: {m['text']}")


asyncio.run(main())
