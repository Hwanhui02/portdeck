# portdeck

Turn your localhost dev servers on and off from one page.

- One file, Python standard library only. No install, no dependencies.
- Register your servers once (name, command, folder, port), then Start / Stop / Restart with a click.
- Live log for each server.
- Shows other dev servers already listening (node, python, ...) and lets you stop them.
- Quitting portdeck stops the servers it started (use `--keep` to leave them running).

Works on macOS and Linux (uses `lsof`). Python 3.8+.

## Run

```bash
python3 portdeck.py
```

Your browser opens at `http://127.0.0.1:7777`.

Options:

```
--port 7777     port for the portdeck page
--no-browser    do not open the browser
--keep          leave servers running when portdeck quits
```

## How it works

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

## License

MIT
