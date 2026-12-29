"""The same server behind the gate, with TEST keys."""
import pathlib
import sys

here = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "tests"))
from kit import make_gate
from gravit_mcp_gate.stdio import run

run(make_gate(clock=None), [sys.executable, str(here / "server.py")])
