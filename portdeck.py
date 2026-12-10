#!/usr/bin/env python3
"""portdeck: start, stop and watch your localhost dev servers from one page.

Standard library only. macOS and Linux (needs `lsof`).
Run:  python3 portdeck.py            then open http://127.0.0.1:7979
"""
import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path(os.environ.get("PORTDECK_HOME") or Path.home() / ".config" / "portdeck")
CONFIG = HOME / "servers.json"
LOGS = HOME / "logs"
TOKEN = secrets.token_urlsafe(24)  # new every run; only the page we serve knows it
PROCS = {}  # server id -> Popen, for servers started by this portdeck run
LOCK = threading.Lock()
ALLOWED_HOSTS = set()
DEFAULT_PORT = 7979


# ---------- config ----------

def load():
    try:
        return json.loads(CONFIG.read_text())
    except FileNotFoundError:
        return []


def save(servers):
    HOME.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(servers, indent=2, ensure_ascii=False))


def find(sid):
    for s in load():
        if s["id"] == sid:
            return s
    return None


# ---------- ports ----------

def parse_lsof(out):
    """Parse `lsof -Fpcn` output into [{pid, cmd, port, addr}], one row per (pid, port)."""
    rows, seen, pid, cmd = [], set(), None, ""
    for line in out.splitlines():
        if not line:
            continue
        key, val = line[0], line[1:]
        if key == "p":
            pid = int(val)
        elif key == "c":
            cmd = val
        elif key == "n":
            addr, _, port = val.rpartition(":")
            if port.isdigit() and (pid, int(port)) not in seen:
                seen.add((pid, int(port)))
                rows.append({"pid": pid, "cmd": cmd, "port": int(port), "addr": addr})
    return sorted(rows, key=lambda r: (r["port"], r["pid"]))


def listening():
    try:
        out = subprocess.run(
            ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fpcn"],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows = parse_lsof(out)
    dirs = cwds({r["pid"] for r in rows})
    home = str(Path.home())
    for r in rows:
        d = dirs.get(r["pid"], "")
        # a dev server usually runs inside its project folder: use that as its name
        r["name"] = folder_name(d) if d and d not in ("/", home) else r["cmd"]
        r["cwd"] = d
    return rows


GENERIC = {"web", "app", "frontend", "backend", "server", "client", "api", "src", "site", "www", "dist"}


def folder_name(d):
    """~/code/shop/web -> shop/web: a bare "web" says nothing."""
    p = Path(d)
    return f"{p.parent.name}/{p.name}" if p.name.lower() in GENERIC else p.name


def cwds(pids):
    """pid -> working directory, one lsof call."""
    if not pids:
        return {}
    try:
        out = subprocess.run(
            ["lsof", "-a", "-p", ",".join(map(str, pids)), "-d", "cwd", "-Fpn"],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    res, pid = {}, None
    for line in out.splitlines():
        if line[:1] == "p":
            pid = int(line[1:])
        elif line[:1] == "n" and pid:
            res[pid] = line[1:]
    return res


def signal_pid(pid, sig, group=False):
    try:
        (os.killpg if group else os.kill)(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


# ---------- server control ----------

def start(s):
    with LOCK:
        p = PROCS.get(s["id"])
        if p and p.poll() is None:
            return
        cwd = os.path.expanduser(s.get("cwd") or "~")
        if not os.path.isdir(cwd):
            raise ValueError(f"folder not found: {cwd}")
        LOGS.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PYTHONUNBUFFERED="1")  # live logs for Python servers
        if s.get("port"):
            env["PORT"] = str(s["port"])
        with open(LOGS / f"{s['id']}.log", "ab") as log:
            log.write(f"\n--- portdeck: starting `{s['cmd']}` in {cwd} ---\n".encode())
            log.flush()
            # login shell so PATH from your shell profile (nvm, pyenv, ...) is there
            PROCS[s["id"]] = subprocess.Popen(
                [os.environ.get("SHELL", "/bin/sh"), "-lc", s["cmd"]],
                cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,  # own process group, so stop kills the whole tree
            )


def stop(s):
    with LOCK:
        p = PROCS.pop(s["id"], None)
    if p and p.poll() is None:
        signal_pid(p.pid, signal.SIGTERM, group=True)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            signal_pid(p.pid, signal.SIGKILL, group=True)
            p.wait()
    # Started outside portdeck (or a child escaped the group): stop whoever holds the port.
    if s.get("port"):
        for r in listening():
            if r["port"] == s["port"]:
                signal_pid(r["pid"], signal.SIGTERM)


def state():
    ports = listening()
    by_port = {}
    for r in ports:
        by_port.setdefault(r["port"], r)
    servers = []
    for s in load():
        p = PROCS.get(s["id"])
        alive = bool(p and p.poll() is None)
        hit = by_port.get(s.get("port"))
        if hit or (alive and not s.get("port")):
            status = "on"
        elif alive:
            status = "starting"
        else:
            status = "off"
        servers.append({
            **s,
            "status": status,
            "pid": hit["pid"] if hit else (p.pid if alive else None),
            "exit": p.returncode if p and not alive else None,
        })
    return {"servers": servers, "ports": [r for r in ports if r["pid"] != os.getpid()]}


def tail(sid, n=300):
    try:
        lines = (LOGS / f"{sid}.log").read_text(errors="replace").splitlines()
    except FileNotFoundError:
        return ""
    return "\n".join(lines[-n:])


def add(body):
    name = str(body.get("name") or "").strip()
    cmd = str(body.get("cmd") or "").strip()
    if not name or not cmd:
        raise ValueError("name and command are required")
    port = body.get("port")
    port = int(port) if str(port or "").strip() else None
    if port is not None and not 0 < port < 65536:
        raise ValueError("port must be 1-65535")
    servers = load()
    entry = {"name": name, "cmd": cmd, "cwd": str(body.get("cwd") or "").strip(), "port": port}
    # same name or same port = same server: update it instead of adding a duplicate
    for s in servers:
        if s["name"].lower() == name.lower() or (port and s.get("port") == port):
            s.update(entry)
            save(servers)
            return s
    entry["id"] = secrets.token_hex(4)
    save(servers + [entry])
    return entry


# ---------- MCP (lets AI assistants drive portdeck) ----------

def _tool(name, desc, props=None, required=()):
    return {"name": name, "description": desc,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(required)}}


_SERVER = {"server": {"type": "string", "description": "server id or name"}}
TOOLS = [
    _tool("list_servers", "List registered localhost servers with status (on, starting, off), port and pid."),
    _tool("list_ports", "List every process listening on a TCP port."),
    _tool("add_server", "Register (or update, matched by name or port) a web/dev server so the user can "
          "turn it on and off from the portdeck page. Call this whenever you create or run a server. "
          "Use a short, clear project name: the user identifies servers by name. Always set the port.", {
        "name": {"type": "string"},
        "cmd": {"type": "string", "description": "shell command, e.g. npm run dev"},
        "cwd": {"type": "string", "description": "project folder, e.g. ~/code/app"},
        "port": {"type": "integer"},
    }, ["name", "cmd"]),
    _tool("start_server", "Start a registered server and wait until its port is listening.", _SERVER, ["server"]),
    _tool("stop_server", "Stop a registered server.", _SERVER, ["server"]),
    _tool("restart_server", "Restart a registered server.", _SERVER, ["server"]),
    _tool("server_log", "Read the last lines of a server's log.",
          dict(_SERVER, lines={"type": "integer", "description": "default 100"}), ["server"]),
]


def pick(key):
    key = str(key or "").strip().lower()
    for s in load():
        if key in (s["id"], s["name"].lower()):
            return s
    raise ValueError(f"no server named {key!r}; call list_servers")


def status_of(sid):
    return next(x for x in state()["servers"] if x["id"] == sid)


def mcp_call(name, a):
    if name == "list_servers":
        return state()["servers"]
    if name == "list_ports":
        return listening()
    if name == "add_server":
        return add(a)
    if name not in ("start_server", "stop_server", "restart_server", "server_log"):
        raise ValueError(f"unknown tool {name!r}")
    s = pick(a.get("server"))
    if name == "server_log":
        return tail(s["id"], int(a.get("lines") or 100)) or "(empty log)"
    if name != "start_server":
        stop(s)
    if name != "stop_server":
        start(s)
        for _ in range(40):  # up to 20s for the port to open
            st = status_of(s["id"])
            if st["status"] != "starting":
                break
            time.sleep(0.5)
    return dict(status_of(s["id"]), log=tail(s["id"], 20))


INSTRUCTIONS = (
    "portdeck is the user's switchboard for local web servers. Whenever you create, set up or run a "
    "web server, dev server or API for the user, register it with add_server (clear project name, the "
    "start command, the project folder, the port), then start it with start_server instead of running "
    "it yourself in the background. The user turns servers on and off by name on the portdeck page "
    f"(http://127.0.0.1:{DEFAULT_PORT})."
)


def run_mcp(stdin=sys.stdin, stdout=sys.stdout):
    """MCP over stdio: newline-delimited JSON-RPC 2.0. Servers it starts keep running after it exits."""
    for line in stdin:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        mid, method, p = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:  # notification, no reply
            continue
        reply = {"jsonrpc": "2.0", "id": mid}
        if method == "initialize":
            reply["result"] = {"protocolVersion": p.get("protocolVersion", "2025-06-18"),
                               "capabilities": {"tools": {}},
                               "serverInfo": {"name": "portdeck", "version": "0.3.0"},
                               "instructions": INSTRUCTIONS}
        elif method == "ping":
            reply["result"] = {}
        elif method == "tools/list":
            reply["result"] = {"tools": TOOLS}
        elif method == "tools/call":
            try:
                out = mcp_call(p.get("name"), p.get("arguments") or {})
                text = out if isinstance(out, str) else json.dumps(out, indent=2, ensure_ascii=False)
                reply["result"] = {"content": [{"type": "text", "text": text}]}
            except (ValueError, TypeError) as e:
                reply["result"] = {"content": [{"type": "text", "text": str(e)}], "isError": True}
        else:
            reply["error"] = {"code": -32601, "message": f"unknown method {method}"}
        stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
        stdout.flush()


# ---------- http ----------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        # Host check blocks DNS rebinding; the token blocks other sites posting to us (CSRF).
        if self.headers.get("Host", "") not in ALLOWED_HOSTS:
            self.reply(403, {"error": "bad host"})
            return False
        if self.path.startswith("/api/") and not secrets.compare_digest(
                self.headers.get("X-Token", ""), TOKEN):
            self.reply(403, {"error": "bad token"})
            return False
        return True

    def do_GET(self):
        if not self.allowed():
            return
        parts = self.path.strip("/").split("/")
        if self.path == "/":
            self.reply(200, PAGE.replace("__TOKEN__", TOKEN).encode(), "text/html; charset=utf-8")
        elif self.path == "/api/state":
            self.reply(200, state())
        elif len(parts) == 4 and parts[:2] == ["api", "servers"] and parts[3] == "log":
            self.reply(200, tail(parts[2]).encode(), "text/plain; charset=utf-8")
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed():
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(size, 65536)) or b"{}")
            parts = self.path.strip("/").split("/")
            if self.path == "/api/servers":
                add(body)
            elif self.path == "/api/kill":
                pid = int(body.get("pid"))
                if pid not in {r["pid"] for r in listening()}:
                    raise ValueError("can only stop processes that are listening on a port")
                signal_pid(pid, signal.SIGTERM)
            elif len(parts) == 4 and parts[:2] == ["api", "servers"]:
                s = find(parts[2])
                if not s:
                    raise ValueError("unknown server")
                action = parts[3]
                if action == "start":
                    start(s)
                elif action == "stop":
                    stop(s)
                elif action == "restart":
                    stop(s)
                    start(s)
                elif action == "delete":
                    stop(s)
                    save([x for x in load() if x["id"] != s["id"]])
                else:
                    raise ValueError("unknown action")
            else:
                return self.reply(404, {"error": "not found"})
            self.reply(200, {"ok": True})
        except (ValueError, TypeError, json.JSONDecodeError) as e:
            self.reply(400, {"error": str(e)})


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>portdeck</title>
<style>
:root{--bg:#0f1115;--panel:#171a21;--line:#262b36;--text:#e6e8ee;--dim:#8a91a3;--on:#3ddc84;--start:#f5b942;--off:#5a6172;--danger:#ff6b6b;--accent:#7aa2ff}
@media (prefers-color-scheme: light){:root{--bg:#f6f7f9;--panel:#fff;--line:#e3e6ec;--text:#1b1f29;--dim:#6b7285;--off:#b4bac7;--accent:#3462e0}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:960px;margin:0 auto;padding:32px 20px 60px}
h1{font-size:20px;margin:0 0 4px}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--dim);margin:32px 0 10px}
.sub{color:var(--dim);margin:0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px}
.row{display:grid;grid-template-columns:14px 1fr auto;gap:12px;align-items:center;padding:12px 14px;border-top:1px solid var(--line)}
.row:first-child{border-top:0}
.dot{width:10px;height:10px;border-radius:50%;background:var(--off)}
.dot.on{background:var(--on);box-shadow:0 0 8px var(--on)}
.dot.starting{background:var(--start)}
.name{font-weight:600}
.meta{color:var(--dim);font:12px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;word-break:break-all}
.meta a{color:var(--accent)}
.btns{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
button{font:inherit;font-size:13px;border:1px solid var(--line);background:transparent;color:var(--text);border-radius:7px;padding:5px 11px;cursor:pointer}
button:hover{border-color:var(--dim)}
button:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
button.stop{border-color:var(--danger);color:var(--danger)}
.empty{padding:18px 14px;color:var(--dim)}
form{display:grid;grid-template-columns:1fr 2fr 2fr 90px auto;gap:8px;padding:12px}
input{font:inherit;font-size:13px;padding:7px 9px;border-radius:7px;border:1px solid var(--line);background:var(--bg);color:var(--text);min-width:0}
pre{margin:0;padding:12px 14px;max-height:360px;overflow:auto;font:12px/1.45 ui-monospace,Menlo,monospace;white-space:pre-wrap;word-break:break-all}
.loghead{display:flex;justify-content:space-between;align-items:center;padding:8px 14px;border-bottom:1px solid var(--line)}
#err{color:var(--danger);min-height:20px;margin-top:8px}
@media (max-width:700px){form{grid-template-columns:1fr}.row{grid-template-columns:14px 1fr}.btns{grid-column:1/-1;justify-content:flex-start}}
</style></head><body><main>
<h1>portdeck</h1>
<p class="sub">Your localhost servers, one click on or off.</p>
<div id="err" role="alert"></div>

<h2>My servers</h2>
<div class="card" id="servers"></div>

<h2>Add server</h2>
<div class="card"><form id="add">
  <input name="name" placeholder="Name" aria-label="Name" required>
  <input name="cmd" placeholder="Command, e.g. npm run dev" aria-label="Command" required>
  <input name="cwd" placeholder="Folder, e.g. ~/code/my-app" aria-label="Folder">
  <input name="port" placeholder="Port" aria-label="Port" inputmode="numeric">
  <button class="primary">Add</button>
</form></div>

<div id="logbox" hidden>
  <h2>Log</h2>
  <div class="card"><div class="loghead"><span id="logname"></span><button id="logclose">Close</button></div><pre id="log"></pre></div>
</div>

<h2>Other listening ports <label class="sub" style="text-transform:none;letter-spacing:0;font-weight:400"><input type="checkbox" id="all"> show all apps</label></h2>
<div class="card" id="ports"></div>
</main>
<script>
const TOKEN = "__TOKEN__";
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let logId = null, logName = "";

async function api(path, body) {
  const r = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: {"X-Token": TOKEN, "Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const isJson = (r.headers.get("Content-Type") || "").includes("json");
  const data = isJson ? await r.json() : await r.text();
  if (!r.ok) throw new Error(data.error || data);
  return data;
}

async function act(fn) {
  $("#err").textContent = "";
  try { await fn(); } catch (e) { $("#err").textContent = e.message; }
  refresh();
}

const link = (port) => port ? `<a href="http://localhost:${port}" target="_blank" rel="noopener">localhost:${port}</a>` : "no port";

function renderServers(list) {
  if (!list.length) return `<div class="empty">No servers yet. Add one below.</div>`;
  return list.map((s) => {
    const on = s.status !== "off";
    const label = {on: "running", starting: "starting…", off: s.exit != null ? `stopped (exit ${s.exit})` : "stopped"}[s.status];
    return `<div class="row">
      <span class="dot ${s.status}" title="${label}"></span>
      <div><div class="name">${esc(s.name)} <span class="meta">· ${label}${s.pid ? " · pid " + s.pid : ""}</span></div>
        <div class="meta">${link(s.port)} · ${esc(s.cmd)}${s.cwd ? " · " + esc(s.cwd) : ""}</div></div>
      <div class="btns">
        <button class="${on ? "stop" : "primary"}" data-act="${on ? "stop" : "start"}" data-id="${s.id}">${on ? "Stop" : "Start"}</button>
        <button data-act="restart" data-id="${s.id}">Restart</button>
        <button data-log="${s.id}" data-name="${esc(s.name)}">Log</button>
        <button data-act="delete" data-id="${s.id}" aria-label="Delete ${esc(s.name)}">Delete</button>
      </div></div>`;
  }).join("");
}

// ponytail: name allowlist for "dev servers"; anything else shows with "show all apps"
const DEV = /^(node|python|ruby|java|deno|bun|php|dotnet|uvicorn|gunicorn|puma|rails|nginx|httpd|caddy|postgres|mysqld|redis|mongod|com\.docker|docker|vite|esbuild|hugo|jekyll|flask)/i;
function renderPorts(ports, mine) {
  const rest = ports.filter((p) => !mine.has(p.port) && ($("#all").checked || DEV.test(p.cmd)));
  if (!rest.length) return `<div class="empty">Nothing else is listening.</div>`;
  return rest.map((p) => `<div class="row">
      <span class="dot on"></span>
      <div><div class="name">${esc(p.name)}</div><div class="meta">${link(p.port)} · ${esc(p.cmd)} · pid ${p.pid}${p.cwd ? " · " + esc(p.cwd) : ""}</div></div>
      <div class="btns"><button class="stop" data-kill="${p.pid}" data-name="${esc(p.name)}">Stop</button></div>
    </div>`).join("");
}

async function refresh() {
  try {
    const st = await api("/api/state");
    // only touch the DOM when something changed, so clicks and keyboard focus survive polling
    const set = (el, html) => { if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; } };
    set($("#servers"), renderServers(st.servers));
    set($("#ports"), renderPorts(st.ports, new Set(st.servers.map((s) => s.port).filter(Boolean))));
    if (logId) {
      const pre = $("#log"), atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 4;
      pre.textContent = await api(`/api/servers/${logId}/log`) || "(empty)";
      if (atBottom) pre.scrollTop = pre.scrollHeight;
    }
  } catch (e) { $("#err").textContent = "portdeck is not reachable: " + e.message; }
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.act) {
    if (b.dataset.act === "delete" && !confirm("Delete this server from the list?")) return;
    act(() => api(`/api/servers/${b.dataset.id}/${b.dataset.act}`, {}));
  } else if (b.dataset.kill) {
    if (!confirm(`Stop ${b.dataset.name} (pid ${b.dataset.kill})?`)) return;
    act(() => api("/api/kill", {pid: Number(b.dataset.kill)}));
  } else if (b.dataset.log) {
    logId = b.dataset.log; $("#logname").textContent = b.dataset.name; $("#logbox").hidden = false; refresh();
  }
});
$("#all").onchange = refresh;
$("#logclose").onclick = () => { logId = null; $("#logbox").hidden = true; };
$("#add").onsubmit = (e) => {
  e.preventDefault();
  const form = e.target, body = Object.fromEntries(new FormData(form));
  act(async () => { await api("/api/servers", body); form.reset(); });
};
refresh();
setInterval(refresh, 2000);
</script></body></html>
"""


LABEL = "io.github.portdeck"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def launch_agent(install, port):
    """Run portdeck in the background from login on, restarted if it dies (macOS launchd)."""
    if sys.platform != "darwin":
        sys.exit("--install is macOS only; on Linux use a systemd user service")
    import plistlib
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", domain, str(PLIST)], capture_output=True)
    if not install:
        PLIST.unlink(missing_ok=True)
        print("portdeck no longer starts at login")
        return
    HOME.mkdir(parents=True, exist_ok=True)
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "SHELL": os.environ.get("SHELL", "/bin/zsh")}
    if os.environ.get("PORTDECK_HOME"):
        env["PORTDECK_HOME"] = os.environ["PORTDECK_HOME"]
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [sys.executable, os.path.abspath(__file__), "--no-browser", "--port", str(port)],
        "EnvironmentVariables": env,  # launchd has a bare PATH; keep the one npm/python came from
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardErrorPath": str(HOME / "portdeck.err.log"),
    }))
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], check=True)
    print(f"portdeck is always on now: http://127.0.0.1:{port}  (undo: --uninstall)")


def main():
    ap = argparse.ArgumentParser(description="Start and stop your localhost dev servers from one page.")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--keep", action="store_true", help="leave servers running when portdeck quits")
    ap.add_argument("--mcp", action="store_true", help="run as an MCP server on stdio for AI assistants")
    ap.add_argument("--install", action="store_true", help="macOS: start portdeck at login, always on")
    ap.add_argument("--uninstall", action="store_true", help="macOS: undo --install")
    args = ap.parse_args()
    if args.mcp:
        return run_mcp()
    if args.install or args.uninstall:
        return launch_agent(args.install, args.port)

    ALLOWED_HOSTS.update({f"127.0.0.1:{args.port}", f"localhost:{args.port}"})
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}"
    print(f"portdeck on {url}  (config: {CONFIG})  Ctrl+C to quit")
    def quit_(*_):  # closing the terminal or `kill` should clean up like Ctrl+C
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, quit_)
    signal.signal(signal.SIGHUP, quit_)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if not args.keep:
            for sid, p in list(PROCS.items()):
                if p.poll() is None:
                    print(f"stopping {sid}")
                    signal_pid(p.pid, signal.SIGTERM, group=True)


if __name__ == "__main__":
    sys.exit(main())
