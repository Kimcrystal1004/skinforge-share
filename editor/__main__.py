"""실행: python -m editor"""

import argparse
import socket
import subprocess
import sys
import threading
import webbrowser

from .update import update

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7870)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--updated", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.port}"
    try:
        socket.create_connection(("127.0.0.1", a.port), 1).close()
    except OSError:
        pass
    else:
        print(f"편집기가 이미 켜져 있어요: {url}")
        if not a.no_browser:
            webbrowser.open(url)
        sys.exit()
    if not a.updated and update():
        sys.exit(subprocess.call([sys.executable, "-m", "editor", *sys.argv[1:], "--updated"]))      # 새 코드로 다시 켠다

    import uvicorn

    from .server import create_app
    from .store import Store

    print(f"스킨 편집기: {url}  (끄려면 이 창을 닫으세요)")
    if not a.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    store = Store()
    threading.Thread(target=store.tips.update, daemon=True).start()
    uvicorn.run(create_app(store), host="127.0.0.1", port=a.port, log_level="warning")
