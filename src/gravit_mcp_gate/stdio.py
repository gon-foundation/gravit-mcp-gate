"""Put the gate in front of any stdio MCP server: `run(gate, ["python", "server.py"])`."""
import json
import subprocess
import sys
import threading

from . import loads, _error


def _utf8(stream):
    # MCP stdio is UTF-8 with "\n" line ends. On Windows the console code page is the default.
    try:
        stream.reconfigure(encoding="utf-8", newline="\n")
    except (AttributeError, ValueError):
        pass
    return stream


def _line(msg):
    # ASCII escapes make the wire independent of how the stream is encoded.
    return json.dumps(msg, ensure_ascii=True) + "\n"


def run(gate, command, stdin=None, stdout=None):
    stdin, stdout = stdin or _utf8(sys.stdin), stdout or _utf8(sys.stdout)
    lock = threading.Lock()

    def out(msg):
        if msg is not None:
            with lock:
                stdout.write(_line(msg))
                stdout.flush()

    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)  # bytes, no newline translation

    def pump():
        for raw in child.stdout:
            line = raw.decode("utf-8", "replace")
            if not line.strip():
                continue
            try:
                text = _line(loads(line))  # one reading for both sides, as for requests
            except ValueError:
                text = line.encode("ascii", "backslashreplace").decode("ascii")
            try:
                with lock:
                    stdout.write(text)
                    stdout.flush()
            except (OSError, ValueError):
                return  # the client is gone

    def forward(msg):  # the answer comes back through pump()
        child.stdin.write(_line(msg).encode("ascii"))
        child.stdin.flush()

    t = threading.Thread(target=pump, daemon=True)
    t.start()
    try:
        for line in stdin:
            if not line.strip():
                continue
            try:
                msg = loads(line)
            except ValueError:
                out(_error(None, "not valid JSON"))
                continue
            try:
                out(gate.handle(msg, forward))
            except (OSError, ValueError):
                rid = msg.get("id") if isinstance(msg, dict) else None
                out(_error(rid, "the MCP server cannot be reached; the outcome is unknown"))
    finally:
        child.stdin.close()
        child.wait(timeout=10)
        t.join(timeout=5)
