"""스킨 하나의 작업 기록. output/editor/<id>/ 에 저장하고, 버전 파일은 덮어쓰지 않는다."""

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import maker, skin, tips
from .skin import SkinError
from .tools import Workspace

ROOT = Path(__file__).resolve().parent.parent / "output" / "editor"


class Project:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.Lock()          # 한 번에 한 요청만
        self.stop = threading.Event()
        self.edit = threading.Lock()          # draft 를 보거나 바꾸는 짧은 순간에만 잡는다
        self.draft = None                     # 클로드 앱에서 고치는 중인 작업본 (아직 저장 안 됨)
        self.rev = 0                          # 화면이 새로 그릴 때를 알 수 있게 바뀔 때마다 올린다
        self.activity = None
        self.meta = json.loads((self.folder / "project.json").read_text("utf-8"))
        path = self.folder / "history.json"
        self.history = json.loads(path.read_text("utf-8")) if path.exists() else []

    @classmethod
    def create(cls, root, name, data, label="처음 스킨"):
        tex = skin.load(data)
        folder = Path(root) / (time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3))
        folder.mkdir(parents=True)
        meta = {"id": folder.name, "name": Path(name or "skin").stem[:80], "model": skin.guess_model(tex),
                "current": 1, "seen": None, "cost": 0.0, "refs": [], "chat": [],
                "versions": [{"n": 1, "parent": None, "label": label, "time": time.time()}]}
        (folder / "v001.png").write_bytes(data)
        _write(folder / "project.json", meta)
        return cls(folder)

    @property
    def current(self):
        return self.meta["current"]

    def path(self, n):
        if not any(v["n"] == n for v in self.meta["versions"]):
            raise SkinError(f"v{n} 버전이 없어요.")
        return self.folder / f"v{n:03d}.png"

    def texture(self, n=None):
        return skin.load(self.path(n or self.current).read_bytes())

    def workspace(self):
        return Workspace(self.texture(), self.meta["model"], self.references(),
                         lambda n: self.texture(n) if any(v["n"] == n for v in self.meta["versions"]) else None)

    def save_draft(self, label):
        n = self.add_version(self.draft.tex, label, sum(self.draft.changed.values()))
        self.draft = None
        self.save()
        return n

    def add_version(self, tex, label, changed):
        n = max(v["n"] for v in self.meta["versions"]) + 1
        matched = skin.match_seams(tex, self.meta["model"], self.texture())
        changed += int((matched != tex).any(-1).sum())
        tex = matched
        with open(self.folder / f"v{n:03d}.png", "xb") as f:
            f.write(skin.png(tex))
        self.meta["versions"].append({"n": n, "parent": self.current, "label": label[:60],
                                      "time": time.time(), "changed": changed})
        self.meta["current"] = n
        return n

    def add_reference(self, name, data):
        skin.load(data)                       # 스킨이 맞는지 확인
        ref = f"ref{len(self.meta['refs']) + 1}"
        (self.folder / f"{ref}.png").write_bytes(data)
        self.meta["refs"].append({"id": ref, "name": Path(name or ref).stem[:80]})
        self.save()
        return ref

    def references(self):
        out = {}
        for r in self.meta["refs"]:
            tex = skin.load((self.folder / f"{r['id']}.png").read_bytes())
            out[r["id"]] = (tex, skin.guess_model(tex))
        return out

    def save(self):
        _write(self.folder / "project.json", self.meta)

    def save_history(self, history):
        self.history = history
        _write(self.folder / "history.json", history)


def _write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    os.replace(tmp, path)


class Store:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self._open = {}
        self.active = None                    # 화면에 열려 있는 스킨
        self.library = maker.Library(self.root / "references")
        self.tips = tips.Tips(self.root)
        self.picks = self._saved()            # 화면에서 고른 것 {"base": 번호, "top": 번호, ...}. 기본 스킨만 저장해 둔다
        self.shown = None                     # 채팅에서 만들거나 연 스킨 {"id", "time"}. 화면이 보고 바로 연다
        self._lock = threading.Lock()

    def _saved(self):
        try:
            n = json.loads((self.root / "settings.json").read_text("utf-8"))["base"]
            return self.library.check_refs({"base": n})
        except (OSError, ValueError, KeyError, TypeError, SkinError):
            return {}

    def pick(self, picks):
        self.picks = self.library.check_refs(picks)
        self.root.mkdir(parents=True, exist_ok=True)
        _write(self.root / "settings.json", {"base": self.picks.get("base")})
        return self.picks

    def create(self, name, data, label="처음 스킨"):
        p = Project.create(self.root, name, data, label)
        with self._lock:
            self._open[p.meta["id"]] = p
        return p

    def get(self, pid):
        if not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{6}", pid):
            return None
        with self._lock:
            if pid not in self._open:
                if not (self.root / pid / "project.json").exists():
                    return None
                self._open[pid] = Project(self.root / pid)
            return self._open[pid]

    def show(self, pid):
        self.active = pid
        self.shown = {"id": pid, "time": time.time()}

    def recent(self, limit=12):
        if not self.root.exists():
            return []
        folders = [f for f in self.root.iterdir() if (f / "project.json").exists()]
        folders.sort(key=lambda f: (f / "project.json").stat().st_mtime, reverse=True)
        out = []
        for f in folders[:limit]:
            p = self.get(f.name)
            if p:
                out.append({"id": f.name, "name": p.meta["name"], "current": p.current})
        return out
