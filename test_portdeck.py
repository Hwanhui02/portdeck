"""Run: python3 test_portdeck.py"""
import io
import json
import os
import tempfile

os.environ["PORTDECK_HOME"] = tempfile.mkdtemp()
import portdeck  # noqa: E402  (must read PORTDECK_HOME at import)

# lsof parsing
out = "p100\ncnode\nf21\nn*:3000\nf22\nn[::1]:3000\np200\ncPython\nf3\nn127.0.0.1:8000\n"
assert portdeck.parse_lsof(out) == [
    {"pid": 100, "cmd": "node", "port": 3000, "addr": "*"},
    {"pid": 200, "cmd": "Python", "port": 8000, "addr": "127.0.0.1"},
]
assert portdeck.parse_lsof("") == []

# MCP round trip: handshake, list tools, add + start + stop a real server
PORT = 8199
msgs = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "add_server", "arguments": {
        "name": "web", "cmd": "python3 -m http.server $PORT", "cwd": tempfile.gettempdir(), "port": PORT}}},
    {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "start_server", "arguments": {"server": "web"}}},
    {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "stop_server", "arguments": {"server": "WEB"}}},
    {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "start_server", "arguments": {"server": "nope"}}},
]
sink = io.StringIO()
portdeck.run_mcp(io.StringIO("".join(json.dumps(m) + "\n" for m in msgs)), sink)
r = {x["id"]: x for x in map(json.loads, sink.getvalue().splitlines())}

assert sorted(r) == [1, 2, 3, 4, 5, 6], "notification must get no reply"
assert r[1]["result"]["serverInfo"]["name"] == "portdeck"
assert "start_server" in {t["name"] for t in r[2]["result"]["tools"]}
assert json.loads(r[4]["result"]["content"][0]["text"])["status"] == "on", r[4]
assert json.loads(r[5]["result"]["content"][0]["text"])["status"] == "off", r[5]
assert r[6]["result"]["isError"] is True
assert "add_server" in r[1]["result"]["instructions"]

# add_server twice with same name or port updates instead of duplicating
a = portdeck.add({"name": "api", "cmd": "x", "cwd": "/tmp", "port": 9001})
b = portdeck.add({"name": "API", "cmd": "y", "cwd": "/tmp", "port": 9001})
c = portdeck.add({"name": "renamed", "cmd": "z", "cwd": "/tmp", "port": 9001})
assert a["id"] == b["id"] == c["id"] and [s["name"] for s in portdeck.load()].count("renamed") == 1
# command line of a running process, relative to its folder
assert portdeck.command_of(os.getpid(), os.getcwd()) == "python3 test_portdeck.py", portdeck.command_of(os.getpid(), os.getcwd())

# a server found running in a home project folder is remembered; deleting it keeps it away
d = tempfile.mkdtemp(dir=os.path.expanduser("~"))
try:
    row = {"pid": os.getpid(), "cmd": "Python", "port": 8188, "addr": "*", "cwd": d, "dev": True, "name": "proj"}
    portdeck.adopt([row])
    got = [s for s in portdeck.load() if s["port"] == 8188]
    assert len(got) == 1 and got[0]["cwd"] == d and got[0]["cmd"].startswith("python3"), got
    portdeck.ignore(got[0])
    portdeck.save([s for s in portdeck.load() if s["port"] != 8188])
    portdeck.SEEN.clear()
    portdeck.adopt([row])
    assert not [s for s in portdeck.load() if s["port"] == 8188], "deleted server came back"
finally:
    os.rmdir(d)
# ports are unique per server
portdeck.add({"name": "one", "cmd": "x", "port": 9100})
try:
    portdeck.add({"name": "two", "cmd": "x", "port": 9100})
    raise AssertionError("duplicate port accepted")
except ValueError as e:
    assert "belongs to one" in str(e)
assert portdeck.free_port(9100) == 9101

# another process (CLI, app) sees and stops a server this one started; stop leaves other folders alone
import socket, subprocess, sys, time
srv = portdeck.add({"name": "pidfile", "cmd": "python3 -m http.server 8197", "cwd": "/tmp", "port": 8197})
portdeck.start(srv)
p = portdeck.PROCS.pop(srv["id"])
assert portdeck.started_pid(srv["id"]) == p.pid
for _ in range(50):
    if portdeck.status_of(srv["id"])["status"] == "on":
        break
    time.sleep(0.2)
out = subprocess.run([sys.executable, "portdeck.py", "--call", "list_servers"], capture_output=True, text=True).stdout
assert [s for s in json.loads(out) if s["name"] == "pidfile"][0]["status"] == "on", out
portdeck.stop(dict(srv, id="other", cwd="/usr"))  # same port, different folder
assert p.poll() is None, "stopped another folder's server"
portdeck.stop(srv)
p.wait(5)
assert portdeck.status_of(srv["id"])["status"] == "off"
print("ok")
