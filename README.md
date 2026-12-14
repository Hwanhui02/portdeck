# portdeck

Turn your localhost dev servers on and off from one page.

- One file, Python standard library only. No install, no dependencies.
- Every dev server you run from a project folder is picked up automatically (name from the folder, start command, port) and stays listed after it stops, so you can start it again with a click. Or register one by hand.
- Start opens the site in your browser once it is up (the app brings an already open tab to the front instead of opening another).
- Each server owns its port: a port another server owns is refused, and portdeck suggests a free one.
- Live log for each server.
- Shows other dev servers already listening (node, python, ...) by name, taken from their project folder, and lets you stop them.
- Quitting portdeck stops the servers it started (use `--keep` to leave them running).

Works on macOS and Linux (uses `lsof`). Python 3.8+.

## Run

```bash
python3 portdeck.py
```

Your browser opens at `http://127.0.0.1:7979`.

### macOS menu bar app

```bash
./macos/build.sh        # needs Xcode Command Line Tools
open build/portdeck.app # or move it to /Applications first
```

portdeck shows up in the Dock with a window listing all your servers, and as a menu bar icon whose panel lists the
running ones. Closing the window keeps it in the menu bar; Cmd+Q quits and stops the servers it started.
Right-click the menu bar icon for "Launch at Login" (off unless you turn it on).

Options:

```
--port 7979     port for the portdeck page
--no-browser    do not open the browser
--keep          leave servers running when portdeck quits
```

## Let an AI assistant run your servers (MCP)

portdeck is also an [MCP](https://modelcontextprotocol.io) server, so Claude Code, Claude Desktop, Cursor and other MCP clients can list, add, start, stop and restart your servers and read their logs.

Claude Code:

```bash
claude mcp add portdeck -- python3 /path/to/portdeck.py --mcp
```

Other clients (JSON config):

```json
{ "mcpServers": { "portdeck": { "command": "python3", "args": ["/path/to/portdeck.py", "--mcp"] } } }
```

portdeck tells the assistant to register every web server it creates or runs, with a clear name and its port. So when an AI builds you a server, it shows up on your portdeck page by name, ready to switch on and off. You can also ask: "start my api server", "why did web crash? check its log".

`add_server` with an existing name updates that entry instead of adding a duplicate. Without a port it gets a free one, passed to the server as `PORT`.

Tools: `list_servers`, `list_ports`, `free_port`, `add_server`, `start_server`, `stop_server`, `restart_server`, `server_log`.
The web page and the MCP mode share the same server list. Servers started by the AI keep running after the AI session ends; stop them from the page or ask the AI.

Note: `add_server` + `start_server` means the AI can run shell commands on your machine. Only connect portdeck to assistants you would also let use your terminal.

## How it works

- Scripts can use it without the page: `python3 portdeck.py --call list_servers`, `--call start_server NAME`, `--call stop_server NAME`.
- Servers are saved in `~/.config/portdeck/servers.json` (change with `PORTDECK_HOME`).
- Logs go to `~/.config/portdeck/logs/<id>.log`.
- Each command runs in your login shell (`$SHELL -lc`), so `npm`, `nvm`, `pyenv` and friends work as in your terminal.
- If you set a port, it is passed as the `PORT` environment variable, and "running" means something listens on that port.
- Stop kills the whole process group, then anything still holding the port.

## Security

portdeck runs commands, so its page is locked down:

- It listens on `127.0.0.1` only.
- Every API call needs a random token that changes each run and is only inside the page portdeck serves. Other websites cannot call it.
- Requests with a foreign `Host` header are refused (blocks DNS rebinding).

Do not expose portdeck on a network.

## Test

```bash
python3 test_portdeck.py
```

---

## 한국어 요약

로컬 개발 서버를 한 페이지에서 켜고 끄는 도구. `python3 portdeck.py` 실행하면 브라우저가 열림.
서버를 한 번 등록(이름·명령어·폴더·포트)하면 클릭으로 시작/중지/재시작, 로그 확인 가능.
설치·의존성 없음. macOS·Linux 지원.
macOS 메뉴바 앱으로도 쓸 수 있음(`./macos/build.sh`). 아이콘 클릭으로 서버 켜고 끄기, 로그인 시 실행은 원할 때만 켬.
`--mcp`로 AI에 연결하면 AI가 웹서버를 만들 때마다 이름·포트로 알아서 등록함.

## License

MIT
