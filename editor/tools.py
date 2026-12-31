"""Claude 가 스킨을 읽고 고칠 때 쓰는 도구."""

import base64
import colorsys
import re

import numpy as np

from . import skin
from .skin import FACES, LAYERS, PARTS, SkinError

_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_SYMBOLS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!$%&*+=?@"

_FACE_PROPS = {
    "part": {"type": "string", "enum": list(PARTS)},
    "layer": {"type": "string", "enum": list(LAYERS)},
    "face": {"type": "string", "enum": list(FACES)},
}


def _obj(props, required=None):
    return {"type": "object", "properties": props, "additionalProperties": False,
            "required": list(props) if required is None else required}


_REGION = _obj({
    "parts": {"type": "array", "items": _FACE_PROPS["part"]},
    "layers": {"type": "array", "items": _FACE_PROPS["layer"]},
    "faces": {"type": "array", "items": _FACE_PROPS["face"]},
})

TOOLS = [
    {
        "name": "read_faces",
        "description": "Read the exact pixels of one or more faces as letter grids with a colour legend. "
                       "Call this before editing a face so you know what is there. '.' is a transparent cell. "
                       "Set skin to a reference id to read a reference skin instead of the one being edited.",
        "input_schema": _obj({
            "targets": {"type": "array", "items": _obj(_FACE_PROPS)},
            "skin": {"type": "string", "description": "'current' (default) or a reference id such as 'ref1'"},
        }, ["targets"]),
    },
    {
        "name": "draw_cells",
        "description": "Draw a small grid onto one face, with its top-left cell at (x, y). Each string in rows is one "
                       "row and each character one cell. '.' leaves the cell as it is, '_' makes it transparent "
                       "(overlay only), and any other character takes its colour from palette. "
                       "Use this for details, shading and anything that is not a plain rectangle.",
        "input_schema": _obj({
            **_FACE_PROPS,
            "x": {"type": "integer"}, "y": {"type": "integer"},
            "rows": {"type": "array", "items": {"type": "string"}},
            "palette": {"type": "object", "additionalProperties": {"type": "string"},
                        "description": "One character to '#rrggbb', for example {\"A\": \"#c0392b\"}"},
        }),
    },
    {
        "name": "fill_rect",
        "description": "Fill a rectangle of one face with one flat colour, or with 'clear' to make it transparent "
                       "(overlay only). Use 'clear' to remove hats, hair or other raised details.",
        "input_schema": _obj({
            **_FACE_PROPS,
            "x": {"type": "integer"}, "y": {"type": "integer"},
            "w": {"type": "integer"}, "h": {"type": "integer"},
            "color": {"type": "string"},
        }),
    },
    {
        "name": "recolor",
        "description": "Change the colour of existing cells while keeping their light and dark shading. Only cells whose "
                       "colour is within tolerance of one of from_colors change, so skin, hair and trim next to them stay. "
                       "Use this for requests like 'make the skirt pink'. to_color becomes the average colour of the result.",
        "input_schema": _obj({
            "region": _REGION,
            "from_colors": {"type": "array", "items": {"type": "string"},
                            "description": "Colours to change, taken from read_faces."},
            "tolerance": {"type": "integer", "description": "0 = exact match only. 30 = nearby shades too. Maximum 120."},
            "to_color": {"type": "string"},
            "contrast": {"type": "number", "description": "1 keeps the shading strength, below 1 softens it. Default 1."},
        }, ["region", "from_colors", "tolerance", "to_color"]),
    },
    {
        "name": "copy_from",
        "description": "Copy whole faces from a reference skin, or from an earlier version of this skin, onto the same "
                       "faces of the current skin. Transparent base cells are never copied. Use this for 'use the outfit of "
                       "this skin' or 'put the head back as it was'.",
        "input_schema": _obj({
            "source": {"type": "string", "description": "A reference id such as 'ref1', or a version such as 'v3'"},
            "region": _REGION,
        }),
    },
    {
        "name": "mirror_limb",
        "description": "Copy one arm or leg onto the opposite one as a mirror image, for one layer or both.",
        "input_schema": _obj({
            "from_part": {"type": "string", "enum": ["right_arm", "left_arm", "right_leg", "left_leg"]},
            "layers": {"type": "array", "items": _FACE_PROPS["layer"]},
        }),
    },
    {
        "name": "look",
        "description": "See the skin rendered in 3D from chosen angles. Call this after editing to check the result, from "
                       "every side you touched. With compare set to true the skin as it was before this request is shown in "
                       "the row above. hide_overlay shows the base layer alone.",
        "input_schema": _obj({
            "views": {"type": "array", "items": {"type": "string", "enum": list(skin.VIEWS)}},
            "compare": {"type": "boolean"},
            "hide_overlay": {"type": "boolean"},
            "skin": {"type": "string", "description": "'current' (default) or a reference id"},
        }, ["views"]),
    },
]


def _rgb(value):
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise SkinError(f"colour must look like #rrggbb, got {value!r}")
    return np.array([int(value[i:i + 2], 16) for i in (1, 3, 5)], np.uint8)


def _hex(c):
    return "#%02x%02x%02x" % tuple(int(v) for v in c[:3])


def _pick(value, allowed, name):
    if value not in allowed:
        raise SkinError(f"{name} must be one of {', '.join(allowed)}, got {value!r}")
    return value


def _int(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        raise SkinError(f"{name} must be a whole number")
    return int(value)


def _list(value, name):
    if not isinstance(value, list) or not value:
        raise SkinError(f"{name} must be a non-empty list")
    return value


def _region(r):
    if not isinstance(r, dict):
        raise SkinError("region must have parts, layers and faces")
    return [(_pick(p, PARTS, "part"), _pick(l, LAYERS, "layer"), _pick(f, FACES, "face"))
            for p in _list(r.get("parts"), "parts")
            for l in _list(r.get("layers"), "layers")
            for f in _list(r.get("faces"), "faces")]


class Workspace:
    """한 번의 요청 동안 고치는 작업본. 끝나야 새 버전으로 저장된다."""

    def __init__(self, tex, model, references=None, version=None):
        self.start = tex.copy()
        self.tex = tex.copy()
        self.model = model
        self.references = references or {}    # {"ref1": (tex, model)}
        self.version = version or (lambda n: None)

    @property
    def changed(self):
        return skin.changed_cells(self.start, self.tex, self.model)

    def _source(self, name):
        if name in (None, "", "current"):
            return self.tex, self.model
        if name in self.references:
            return self.references[name]
        m = re.fullmatch(r"v(\d+)", str(name))
        tex = self.version(int(m.group(1))) if m else None
        if tex is None:
            known = ", ".join(self.references) or "none"
            raise SkinError(f"no skin called {name!r} (references: {known})")
        return tex, self.model

    def _face(self, a):
        key = tuple(_pick(a.get(k), v, k) for k, v in
                    (("part", PARTS), ("layer", LAYERS), ("face", FACES)))
        return skin.face_view(self.tex, *key, self.model), key

    def run(self, name, args):
        """도구를 실행해 (tool_result 내용, 오류인지)를 돌려준다."""
        fn = getattr(self, "_t_" + name, None) if name in {t["name"] for t in TOOLS} else None
        before = self.tex.copy()
        try:
            if fn is None:
                raise SkinError(f"unknown tool {name}")
            if not isinstance(args, dict):
                raise SkinError("tool input must be an object")
            return fn(args), False
        except (SkinError, TypeError, ValueError, KeyError, AttributeError) as e:
            self.tex = before      # 중간까지 칠한 것은 되돌린다
            return f"Error, nothing was changed: {e}", True

    def _report(self, before):
        n = skin.changed_cells(before, self.tex, self.model)
        if not n:
            return "No cells changed."
        return "Changed cells: " + ", ".join(f"{k} {v}" for k, v in n.items())

    def _t_read_faces(self, a):
        tex, model = self._source(a.get("skin"))
        legend, out = {}, []
        for t in _list(a.get("targets"), "targets"):
            key = tuple(_pick(t.get(k), v, k) for k, v in
                        (("part", PARTS), ("layer", LAYERS), ("face", FACES)))
            view = skin.face_view(tex, *key, model)
            if not view[..., 3].any():
                out.append(f"{'/'.join(key)}: all transparent ({view.shape[1]}x{view.shape[0]})")
                continue
            rows = []
            for row in view:
                line = []
                for c in row:
                    if c[3] < 128:
                        line.append(".")
                        continue
                    h = _hex(c)
                    if h not in legend:
                        i = len(legend)
                        legend[h] = _SYMBOLS[i] if i < len(_SYMBOLS) else h
                    line.append(legend[h])
                sep = " " if any(len(s) > 1 for s in line) else ""
                rows.append(sep.join(line))
            out.append(f"{'/'.join(key)} ({view.shape[1]}x{view.shape[0]}):\n" + "\n".join(rows))
        names = " ".join(f"{s}={h}" for h, s in legend.items() if len(s) == 1)
        return (f"Legend: {names}\n\n" if names else "") + "\n\n".join(out)

    def _t_draw_cells(self, a):
        view, key = self._face(a)
        x, y = _int(a.get("x"), "x"), _int(a.get("y"), "y")
        rows, palette = _list(a.get("rows"), "rows"), a.get("palette") or {}
        h, w = view.shape[:2]
        before = self.tex.copy()
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch == ".":
                    continue
                if not (0 <= x + i < w and 0 <= y + j < h):
                    raise SkinError(f"cell ({x + i}, {y + j}) is outside this {w}x{h} face")
                self._set(view[y + j, x + i], "clear" if ch == "_" else palette.get(ch), key, ch)
        return self._report(before)

    def _set(self, cell, color, key, ch=None):
        if color == "clear":
            if key[1] == "base":
                raise SkinError("base layer cells cannot be transparent; paint them a colour instead")
            cell[...] = 0
        elif color is None:
            raise SkinError(f"{ch!r} is not in the palette")
        else:
            cell[..., :3] = _rgb(color)
            cell[..., 3] = 255

    def _t_fill_rect(self, a):
        view, key = self._face(a)
        x, y, w, h = (_int(a.get(k), k) for k in "xywh")
        fh, fw = view.shape[:2]
        if w < 1 or h < 1 or x < 0 or y < 0 or x + w > fw or y + h > fh:
            raise SkinError(f"rectangle does not fit in this {fw}x{fh} face")
        before = self.tex.copy()
        self._set(view[y:y + h, x:x + w], a.get("color"), key)
        return self._report(before)

    def _t_recolor(self, a):
        targets = _region(a.get("region"))
        froms = np.array([_rgb(c) for c in _list(a.get("from_colors"), "from_colors")], int)
        tol = min(max(_int(a.get("tolerance"), "tolerance"), 0), 120)
        contrast = min(max(float(a.get("contrast", 1)), 0), 2)
        goal = _rgb(a.get("to_color")) / 255
        before = self.tex.copy()
        mask = np.zeros((64, 64), bool)
        for t in targets:
            x, y, w, h = skin.rect(*t, self.model)
            mask[y:y + h, x:x + w] = True
        dist = np.sqrt(((self.tex[..., None, :3].astype(int) - froms) ** 2).sum(-1)).min(-1)
        mask &= (self.tex[..., 3] > 127) & (dist <= tol)
        if not mask.any():
            return "No cells matched from_colors in that region."
        # 밝기 차이만 남기고 색은 목표색으로 바꾼다
        light = self.tex[mask][:, :3].astype(float) @ (0.299, 0.587, 0.114) / 255
        gh, gl, gs = colorsys.rgb_to_hls(*goal)
        new = [colorsys.hls_to_rgb(gh, min(max(gl + d * contrast, 0), 1), gs) for d in light - light.mean()]
        self.tex[mask, :3] = (np.array(new) * 255).round().astype(np.uint8)
        return self._report(before)

    def _t_copy_from(self, a):
        src, model = self._source(a.get("source"))
        src, before = src.copy(), self.tex.copy()
        for p, l, f in _region(a.get("region")):
            s = skin.face_view(src, p, l, f, model)
            d = skin.face_view(self.tex, p, l, f, self.model)
            if s.shape[1] > d.shape[1]:       # 넓은 팔 -> 얇은 팔: 가운데 한 줄을 뺀다
                s = np.delete(s, 1, axis=1)
            elif s.shape[1] < d.shape[1]:     # 얇은 팔 -> 넓은 팔: 가운데 한 줄을 겹친다
                s = np.insert(s, 1, s[:, 1], axis=1)
            keep = s[..., 3] > 127 if l == "base" else np.ones(s.shape[:2], bool)
            d[keep] = s[keep]
        return self._report(before)

    def _t_mirror_limb(self, a):
        p = _pick(a.get("from_part"), PARTS[2:], "from_part")
        side, kind = p.split("_")
        q = ("left_" if side == "right" else "right_") + kind
        before = self.tex.copy()
        for l in _list(a.get("layers"), "layers"):
            _pick(l, LAYERS, "layer")
            for f in FACES:
                g = {"left": "right", "right": "left"}.get(f, f)
                skin.face_view(self.tex, q, l, g, self.model)[...] = \
                    skin.face_view(before, p, l, f, self.model)[:, ::-1]
        return self._report(before)

    def _t_look(self, a):
        views = [_pick(v, tuple(skin.VIEWS), "view") for v in _list(a.get("views"), "views")][:6]
        tex, model = self._source(a.get("skin"))
        over = not a.get("hide_overlay")
        rows = [(tex, model)]
        if a.get("compare") and a.get("skin") in (None, "", "current"):
            rows.insert(0, (self.start, self.model))
        img = skin.sheet([[skin.render(t, m, v, overlay=over) for v in views] for t, m in rows])
        note = "Left to right: " + ", ".join(views)
        if len(rows) == 2:
            note += ". Top row: before this request. Bottom row: now."
        return [image_block(skin.png(img)), {"type": "text", "text": note}]


def image_block(data, media_type="image/png"):
    return {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                        "data": base64.standard_b64encode(data).decode()}}
