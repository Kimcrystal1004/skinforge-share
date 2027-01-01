"""레퍼런스 스킨 목록과 기본 스킨을 관리하고, 둘을 겹쳐 새 스킨을 만든다(compose.py)."""

import functools
import hashlib
import json
import os
import re
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import compose, skin
from .skin import SkinError

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "baseskin"
SLOTS = ("base", "top", "bottom", "hair")
COLORS = ("hair", "eyes", "skin", "top", "bottom", "shoes")
PLAIN = 921                  # 아무것도 고르지 않았을 때의 기본 스킨
MINE = 1001                  # 직접 넣은 레퍼런스는 이 번호부터 쓴다
COLOR = {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"}


def _file(n):
    return f"reference ({n}).png"


@functools.cache
def bases():
    """{번호: {"name", "data", "plain"}}. 옷 입은 기본 캐릭터는 901번부터, 피부색만 있는 몸은 921번부터."""
    out = {901 + i: {"name": p.stem, "data": p.read_bytes(), "plain": False}
           for i, p in enumerate(sorted((BASE / "기본").glob("*.png"))[:20])}
    tones = {"warm_normal": ("밝은 피부", "#fbe3d6"), "warm_bright": ("아주 밝은 피부", "#fdf1ea"),
             "cool_normal": ("분홍빛 피부", "#fbdcdc"), "warm_dark": ("살구빛 피부", "#f2c5a0"),
             "warm_dark_dark": ("갈색 피부", "#9a6a4a"), "cool_dark_dark_dark": ("짙은 갈색 피부", "#573522")}
    for i, (key, (name, tone)) in enumerate(tones.items()):
        path = BASE / f"base_{key}.png"
        out[PLAIN + i] = {"name": name, "plain": True, "data": path.read_bytes() if path.exists() else _body(tone)}
    return out


def _body(tone):
    """그림 파일이 없을 때(공유용 버전) 쓰는, 피부와 눈만 있는 몸."""
    rgb = np.array([int(tone[i:i + 2], 16) for i in (1, 3, 5)], float)
    paint = lambda k: (*np.clip(rgb * k, 0, 255).astype(int), 255)
    tex = np.zeros((64, 64, 4), np.uint8)
    for part in skin.PARTS:
        for face in skin.FACES:
            v = skin.face_view(tex, part, "base", face, "slim")
            v[:] = paint(.93 if face in ("right", "left", "bottom") else .96 if face == "back" else 1)
            if face in ("front", "back") and part != "head":
                v[-1] = paint(.92)
    face = skin.face_view(tex, "head", "base", "front", "slim")
    for x, white in ((1, 1), (5, 6)):
        face[4, x:x + 2] = (52, 36, 32, 255)
        face[5, x:x + 2] = (92, 62, 50, 255)
        face[5, white] = (250, 248, 246, 255)
    face[6, [1, 6]] = (*np.clip(rgb * (1, .84, .82), 0, 255).astype(int), 255)
    face[7, 3:5] = paint(.86)
    return skin.png(tex)


@functools.cache
def _builtin():
    """{번호: 설명}. 번호는 baseskin/reference (번호).png 의 번호다."""
    path = BASE / "reference_tags.json"
    tags = json.loads(path.read_text("utf-8")) if path.exists() else {}
    ids = sorted(int(re.search(r"\((\d+)\)", p.name)[1]) for p in BASE.glob("reference (*).png"))
    return {n: _entry(n, tags.get(_file(n), {})) for n in ids}


def _entry(n, tag, mine=False):
    return {"id": n, "top": tag.get("top_style") or "", "bottom": tag.get("bottom_style") or "",
            "tags": tag.get("style_tags") or [], "gender": tag.get("gender") or "", "mine": mine, "tagged": bool(tag)}


@functools.lru_cache(256)
def _draw(data):
    tex = skin.load(data)
    return skin.png(skin.render(tex, skin.guess_model(tex), "front_angle", 108, 168))


TAGS = {
    "top_style": {"type": "string", "description": "The top in a few Korean words, such as '흰 블라우스', '검정 후드', "
                  "'교복 셔츠'. Say 반팔 or 민소매 when the sleeves are short or missing."},
    "bottom_style": {"type": "string", "description": "The bottom in a few Korean words, such as '청바지', '베이지 치마'. "
                     "Always include 반바지 for shorts, and 롱스커트 for long skirts."},
    "top_color": dict(COLOR), "bottom_color": dict(COLOR),
    "style_tags": {"type": "array", "items": {"type": "string"}, "description":
                   "3 to 6 short Korean keywords people would search for: kind of outfit, mood, hair or accessories. "
                   "Include 체크, 줄무늬 or 패턴 when the clothes are patterned."},
    "gender": {"type": "string", "enum": ["여성", "남성", "중성"]},
    "formality": {"type": "string", "enum": ["캐주얼", "세미캐주얼", "포멀", "유니폼", "스포츠"]},
}


def _check_tag(item):
    tag = {k: item.get(k) for k in TAGS}
    if set(item) - set(TAGS) - {"id"}:
        raise SkinError("unknown fields: " + ", ".join(sorted(set(item) - set(TAGS) - {"id"})))
    for key, rule in TAGS.items():
        v = tag[key]
        if key == "style_tags":
            if not isinstance(v, list) or not 1 <= len(v) <= 10 or not all(isinstance(t, str) and t.strip() for t in v):
                raise SkinError("style_tags must be a list of 1 to 10 words.")
            tag[key] = [t.strip()[:20] for t in v]
        elif not isinstance(v, str) or not v.strip():
            raise SkinError(f"{key} is missing.")
        elif "enum" in rule and v not in rule["enum"]:
            raise SkinError(f"{key} must be one of: {', '.join(rule['enum'])}")
        elif "pattern" in rule and not re.fullmatch(rule["pattern"], v):
            raise SkinError(f"{key} must be a colour like #aabbcc.")
        else:
            tag[key] = v.strip()[:60]
    return tag


class Library:
    """기본 레퍼런스와, 사용자가 직접 넣은 레퍼런스. 직접 넣은 것은 output 아래에만 두어 배포되지 않는다."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.rev = 0
        self._lock = threading.RLock()
        path = self.folder / "tags.json"
        self.data = json.loads(path.read_text("utf-8")) if path.exists() else {"next": MINE, "skins": {}}

    def _save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / "tags.tmp"
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, self.folder / "tags.json")
        self.rev += 1

    def path(self, n):
        return (self.folder if n >= MINE else BASE) / _file(n)

    def catalog(self):
        with self._lock:
            mine = {int(k): {**_entry(int(k), v["tag"], True), "name": v["name"]} for k, v in self.data["skins"].items()}
        return {**mine, **_builtin()}

    def add(self, name, data):
        """번호를 돌려준다. 같은 그림이 이미 있으면 None."""
        tex = skin.load(data)
        digest = hashlib.sha256(tex.tobytes()).hexdigest()
        with self._lock:
            if any(v["hash"] == digest for v in self.data["skins"].values()):
                return None
            n = self.data["next"]
            self.folder.mkdir(parents=True, exist_ok=True)
            self.path(n).write_bytes(data)
            self.data["next"] = n + 1
            self.data["skins"][str(n)] = {"name": Path(name or "skin").stem[:80], "hash": digest, "tag": {}}
            self._save()
        return n

    def remove(self, n):
        """목록에서 뺀다. 사용자의 원본이 아니라 여기 복사해 둔 파일만 지운다."""
        with self._lock:
            if self.data["skins"].pop(str(n), None) is None:
                raise SkinError("직접 넣은 레퍼런스만 뺄 수 있어요.")
            self._save()
            self.path(n).unlink(missing_ok=True)

    def tag(self, items):
        if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
            raise SkinError("items must be a list of objects.")
        with self._lock:
            tags = {}
            for item in items:
                key = str(item.get("id"))
                if key not in self.data["skins"]:
                    raise SkinError(f"{key} is not one of the person's own references. Nothing was saved.")
                try:
                    tags[key] = _check_tag(item)
                except SkinError as e:
                    raise SkinError(f"reference {key}: {e} Nothing was saved.") from e
            for key, tag in tags.items():
                self.data["skins"][key]["tag"] = tag
            self._save()
        return len(tags)

    def untagged(self):
        return [r for r in self.catalog().values() if not r["tagged"] and r["mine"]]

    def texture(self, n):
        if n not in self.catalog() and n not in bases():
            raise SkinError(f"there is no reference {n}. Call find_references to see the list.")
        return skin.load(self._bytes(n))

    def _bytes(self, n):
        return bases()[n]["data"] if n in bases() else self.path(n).read_bytes()

    def thumb(self, n):
        self.texture(n)
        return _draw(self._bytes(n))

    def find(self, words):
        """낱말이 많이 맞는 순서로 돌려준다. 낱말이 없으면 전부."""
        words = words.lower().split()
        if not words:
            return list(self.catalog().values())
        hits = [(sum(w in " ".join([r["top"], r["bottom"], r["gender"], *r["tags"], r.get("name", "")]).lower()
                     for w in words), r) for r in self.catalog().values()]
        return [r for score, r in sorted(hits, key=lambda h: -h[0]) if score]

    def heads(self):
        """머리가 똑같은 스킨은 하나만 남긴 번호 목록."""
        seen = {}
        for n in self.catalog():
            seen.setdefault(_head(self.path(n)), n)
        return list(seen.values())

    def contact_sheet(self, ids, columns=6, heads=False):
        """번호를 적은 레퍼런스 모음 그림."""
        cells = []
        for n in ids:
            tex = self.texture(n)
            views = [skin.render(tex, skin.guess_model(tex), v, 108, 168) for v in ("front", "back")]
            if heads:
                views = [v[:112] for v in views]
            img = Image.fromarray(np.pad(np.hstack(views)[..., :3], ((24, 0), (0, 0), (0, 0))))
            ImageDraw.Draw(img).text((6, 1), str(n), fill="white", font_size=18)
            cells.append(np.array(img))
        return skin.sheet([cells[i:i + columns] for i in range(0, len(cells), columns)])

    def check_refs(self, refs):
        known = self.catalog()
        for slot, n in refs.items():
            if slot not in SLOTS or isinstance(n, bool) or not isinstance(n, int) or \
                    n not in known and not (slot == "base" and n in bases()):
                raise SkinError(f"there is no reference {n}. Call find_references to see the list.")
        return dict(refs)

    def make(self, refs, colors):
        """기본 스킨 위에 레퍼런스를 겹친 (PNG, 알려 줄 점) 을 돌려준다. 번호 0 은 일부러 비운다는 뜻이다."""
        refs = {k: v for k, v in refs.items() if v is not None}
        self.check_refs({k: v for k, v in refs.items() if v != 0})
        rgb = _colors(colors)
        base = refs.get("base") or PLAIN
        if base in bases() and bases()[base]["plain"]:
            for slot, what in (("top", "an outfit"), ("hair", "hair and a face")):
                if slot not in refs:
                    raise SkinError(f"the base skin is a plain body, so choose {what}: look at find_references and pass "
                                    f"its number as {slot}, or 0 to draw that part yourself when none fits.")
        get = lambda slot: self.texture(refs[slot]) if refs.get(slot) else None
        tex, model, notes = compose.compose(self.texture(base), get("top"), get("hair"), get("bottom"), rgb)
        return skin.png(skin.match_seams(tex, model)), model, notes


@functools.lru_cache(1024)
def _head(path):
    return hashlib.sha256(skin.load(path.read_bytes())[:16].tobytes()).hexdigest()


def _colors(colors):
    colors = colors or {}
    if not isinstance(colors, dict) or set(colors) - set(COLORS):
        raise SkinError(f"colors can only have: {', '.join(COLORS)}.")
    for key, v in colors.items():
        if not isinstance(v, str) or not re.fullmatch(COLOR["pattern"], v):
            raise SkinError(f"{key} must be a colour like #aabbcc.")
    return {k: tuple(int(v[i:i + 2], 16) for i in (1, 3, 5)) for k, v in colors.items()}
