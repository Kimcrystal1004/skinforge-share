"""공유용 버전의 프로그램 자동 업데이트. 표준 라이브러리만 쓴다.

editor/share.json 이 있는 공유용 버전에서만 움직인다. 새 버전을 따로 풀어 켜지는지 확인한 뒤에 바꾸고, output 은 건드리지 않는다.
"""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOP = HERE.parent
KINDS = (".py", ".html", ".js", ".css", ".json", ".md", ".txt", ".bat", ".ps1")
SAFE = re.compile(r"https://(raw\.githubusercontent|codeload\.github)\.com/|http://127\.0\.0\.1:")


def _get(url, limit, seconds):
    if not SAFE.match(url):
        raise ValueError("unexpected address")
    with urllib.request.urlopen(url, timeout=seconds) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("too big")
    return data


def _version(data):
    v = json.loads(data)["version"]
    if type(v) is not int:
        raise ValueError("bad version")
    return v


def unpack(data, folder):
    """압축 안의 맨 위 폴더를 벗기고, 정해진 종류의 파일만 folder 안에 푼다."""
    folder = folder.resolve()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for i in z.infolist():
            name = i.filename.partition("/")[2]
            if i.is_dir() or not name.endswith(KINDS):
                continue
            to = (folder / name).resolve()
            if folder not in to.parents or i.file_size > 2_000_000:
                raise ValueError("unexpected file")
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(z.read(i))


def update(top=TOP):
    """새 버전으로 바꿨으면 True. 어떤 문제가 생겨도 지금 버전을 그대로 쓴다."""
    here = top / "editor"
    if (top / ".git").exists() or (top / "no-update.txt").exists() or not (here / "share.json").exists():
        return False
    new, old = top / "editor.new", top / "editor.old"
    stage = top / "update.tmp"
    try:
        share = json.loads((here / "share.json").read_text("utf-8"))
        now = _version((here / "version.json").read_bytes())
        if _version(_get(share["version_url"], 10_000, 4)) <= now:
            return False
        print("새 버전을 받고 있어요...")
        data = _get(share["zip_url"], 20_000_000, 60)
        shutil.rmtree(stage, ignore_errors=True)
        unpack(data, stage)
        if _version((stage / "editor" / "version.json").read_bytes()) <= now:
            return False
        wants = "requirements-editor.txt"
        if (stage / wants).read_bytes() != (top / wants).read_bytes():
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--prefer-binary", "-r", str(stage / wants)], check=True)
        subprocess.run([sys.executable, "-c", "import editor.server, editor.connect"], cwd=stage, check=True, timeout=60,
                       capture_output=True)
        shutil.rmtree(old, ignore_errors=True)
        shutil.rmtree(new, ignore_errors=True)
        os.replace(stage / "editor", new)
        os.replace(here, old)
        try:
            os.replace(new, here)
        except OSError:
            os.replace(old, here)
            raise
        for name in (wants, "README.md"):     # 실행 중인 run_editor.bat 은 바꾸면 엉키므로 그대로 둔다
            os.replace(stage / name, top / name)
        print("새 버전으로 바꿨어요.")
        return True
    except Exception as e:
        print(f"업데이트하지 못해서 지금 버전으로 켜요. ({type(e).__name__})")
        return False
    finally:
        for d in (stage, new, old):
            if (here / "server.py").exists():
                shutil.rmtree(d, ignore_errors=True)
