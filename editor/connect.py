"""클로드 앱이 실행하는 작은 다리. 도구 호출을 켜져 있는 편집기로 넘긴다."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parent.parent
sys.path[0] = str(ROOT)     # 어느 폴더에서 실행해도 editor 를 찾게 한다

from editor.connector import handle  # noqa: E402

URL = os.environ.get("SKINFORGE_URL", "http://127.0.0.1:7870/mcp")
AUTO = "SKINFORGE_URL" not in os.environ         # 다른 주소를 쓰라고 정해 두었으면 직접 켜지 않는다
OFFLINE = ("Error: the SkinForge editor is not running. Ask the person to start run_editor.bat in the skinforge folder, "
           "then try again.")
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_out = Lock()


def running():
    try:
        socket.create_connection(("127.0.0.1", 7870), 1).close()
        return True
    except OSError:
        return False


def start():
    """편집기를 켜고 열릴 때까지 기다린다. run_editor.bat 처럼 창이 하나 뜨고, 그 창을 닫으면 꺼진다."""
    options = {}
    if os.name == "nt":
        info = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=7)      # 최소화한 채로
        options = {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": info}
    else:
        options = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "start_new_session": True}
    p = subprocess.Popen([sys.executable, "-m", "editor"], cwd=ROOT, **options)
    end = time.time() + 90             # 새 버전을 받는 시간까지 기다린다
    while time.time() < end and p.poll() is None:
        if running():
            return
        time.sleep(0.3)


def forward(name, args):
    if AUTO and not running():
        start()
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
    req = urllib.request.Request(URL, body.encode(), {"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with _direct.open(req, timeout=200) as r:
            reply = json.load(r)
        if "result" in reply:
            return reply["result"]
        text = f"Error: {reply['error']['message']}"
    except urllib.error.HTTPError as e:
        text = f"Error: the SkinForge editor answered {e.code}."
    except (OSError, ValueError):
        text = OFFLINE
    return {"content": [{"type": "text", "text": text}], "isError": True}


def answer(line):
    try:
        reply = handle(json.loads(line), forward)
    except ValueError:
        reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
    if reply is not None:
        with _out:
            sys.stdout.buffer.write(json.dumps(reply).encode() + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    # 그리는 순서가 바뀌지 않게 하나씩 처리한다
    with ThreadPoolExecutor(1) as pool:
        for raw in sys.stdin.buffer:
            if raw.strip():
                pool.submit(answer, raw)
