"""64x64 스킨의 부위 좌표, 3D 모양, 렌더링.

면 좌표는 모두 '그 면을 정면에서 볼 때' 왼쪽 위가 (0, 0)이다.
right/left 는 캐릭터 기준이다 (캐릭터의 오른쪽 = 정면에서 볼 때 화면 왼쪽).
"""

import io

import numpy as np
from PIL import Image

PARTS = ("head", "body", "right_arm", "left_arm", "right_leg", "left_leg")
LAYERS = ("base", "overlay")
FACES = ("front", "back", "right", "left", "top", "bottom")
MODELS = ("slim", "wide")

# 부위: (폭, 높이, 깊이), 기본 레이어 원점, 겉 레이어 원점
_BOXES = {
    "head": ((8, 8, 8), (0, 0), (32, 0)),
    "body": ((8, 12, 4), (16, 16), (16, 32)),
    "right_arm": ((4, 12, 4), (40, 16), (40, 32)),
    "left_arm": ((4, 12, 4), (32, 48), (48, 48)),
    "right_leg": ((4, 12, 4), (0, 16), (0, 32)),
    "left_leg": ((4, 12, 4), (16, 48), (0, 48)),
}


class SkinError(ValueError):
    """사용자나 모델에게 그대로 보여줄 수 있는 오류."""


def size(part, model):
    w, h, d = _BOXES[part][0]
    return (3 if model == "slim" and part.endswith("arm") else w, h, d)


def rect(part, layer, face, model):
    """텍스처 안에서 이 면이 차지하는 (x, y, 폭, 높이)."""
    w, h, d = size(part, model)
    u, v = _BOXES[part][1 if layer == "base" else 2]
    return {
        "right": (u, v + d, d, h),
        "front": (u + d, v + d, w, h),
        "left": (u + d + w, v + d, d, h),
        "back": (u + 2 * d + w, v + d, w, h),
        "top": (u + d, v, w, d),
        "bottom": (u + d + w, v, w, d),
    }[face]


def face_view(tex, part, layer, face, model):
    """면 하나를 텍스처의 뷰로 돌려준다. 여기에 쓰면 텍스처가 바뀐다."""
    x, y, w, h = rect(part, layer, face, model)
    return tex[y:y + h, x:x + w]


def load(data):
    try:
        img = Image.open(io.BytesIO(data))
        if img.size != (64, 64):
            raise SkinError(f"64x64 스킨만 쓸 수 있어요 (이 파일은 {img.width}x{img.height}).")
        return np.array(img.convert("RGBA"))
    except SkinError:
        raise
    except Exception as e:
        raise SkinError("이미지 파일을 읽지 못했어요.") from e


def png(tex):
    buf = io.BytesIO()
    Image.fromarray(tex, "RGBA" if tex.shape[-1] == 4 else "RGB").save(buf, "PNG")
    return buf.getvalue()


def guess_model(tex):
    """slim 스킨은 팔 뒷면 맨 오른쪽 두 줄(x 54-55)을 쓰지 않는다."""
    return "wide" if tex[20:32, 54:56, 3].any() else "slim"


HELMET = .7                  # 머리 겉 레이어가 이보다 많이 차면 헬멧처럼 두꺼워 보인다


def head_cover(tex):
    """머리 겉 레이어의 뒤, 옆, 위가 채워진 비율."""
    return float(np.mean([(face_view(tex, "head", "overlay", f, "slim")[..., 3] > 127).mean()
                          for f in ("back", "right", "left", "top")]))


SEAMS = (("body", "bottom", -1), ("right_leg", "top", 0), ("left_leg", "top", 0))


def match_seams(tex, model, before=None):
    """몸통 밑면은 몸통 맨 아랫줄, 다리 윗면은 다리 맨 윗줄과 같은 색으로 맞춘 새 텍스처.

    걷거나 앉을 때 이음새에 다른 색이 보이지 않게 한다. before 를 주면 그 줄이 바뀐 부위만 맞춘다.
    """
    def edge(t, part, face, row):
        base, over = (face_view(t, part, l, face, model)[row] for l in LAYERS)
        return np.where(over[:, 3:] > 127, over, base)

    out = tex.copy()
    for part, face, row in SEAMS:
        sides = {f: edge(tex, part, f, row) for f in FACES[:4]}
        if before is not None and all((sides[f] == edge(before, part, f, row)).all() for f in sides):
            continue
        w, _, d = size(part, model)
        new = np.empty((d, w, 4), np.uint8)
        new[:d // 2], new[d // 2:] = sides["back"][::-1], sides["front"]
        new[1:-1, 0], new[1:-1, -1] = sides["right"][1:-1], sides["left"][::-1][1:-1]
        for l in LAYERS:
            v = face_view(out, part, l, face, model)
            put = (v[..., 3] > 127) & (new[..., 3] > 127)     # 비어 있는 겉 레이어는 채우지 않는다
            v[put] = new[put]
    return out


def changed_cells(a, b, model):
    """바뀐 칸 수를 면별로 센다."""
    diff = (a != b).any(-1) & ~((a[..., 3] == 0) & (b[..., 3] == 0))
    out = {}
    for p in PARTS:
        for l in LAYERS:
            for f in FACES:
                x, y, w, h = rect(p, l, f, model)
                n = int(diff[y:y + h, x:x + w].sum())
                if n:
                    out[f"{p}/{l}/{f}"] = n
    return out


# ---------- 3D ----------

# 마크 런처 화면에 맞춰 잰 걷는 자세: 오른다리, 왼다리, 오른팔, 왼팔을 앞뒤로 돌린 각도와 팔을 벌린 각도(라디안)
POSES = {
    "stand": (0, 0, 0, 0, 0),
    "launcher": (0.4695, -0.5188, -0.4176, 0.3126, 0.012),
    "launcher_back": (-0.3925, 0.3891, 0.2569, -0.2642, 0.0214),
}
HEAD_OVER, BODY_OVER = 0.41, 0.25     # 런처에서 겉 레이어가 떠 있는 정도


def posed_quads(model, pose):
    """quads 를 자세에 맞게 돌린다. 화면의 3D 미리보기에 쓴다."""
    leg_r, leg_l, arm_r, arm_l, out = POSES[pose]
    turn = {"right_leg": (leg_r, 0, (-2, 12, 0)), "left_leg": (leg_l, 0, (2, 12, 0)),
            "right_arm": (arm_r, -out, (-5, 22, 0)), "left_arm": (arm_l, out, (5, 22, 0))}
    result = []
    for i, (o, a, b, r, over) in enumerate(quads(model, HEAD_OVER, BODY_OVER)):
        part = PARTS[i // (len(LAYERS) * len(FACES))]
        o, a, b = (np.array(v, float) for v in (o, a, b))
        if part in turn:
            x, z, pivot = turn[part]
            rot = np.array([[np.cos(z), -np.sin(z), 0], [np.sin(z), np.cos(z), 0], [0, 0, 1]]) @ \
                np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
            o, a, b = rot @ (o - pivot) + pivot, rot @ a, rot @ b
        result.append((*(v.round(4).tolist() for v in (o, a, b)), r, over))
    return result


def quads(model, head_over=0.5, body_over=0.25):
    """면 목록: (원점, 가로 벡터, 세로 벡터, 텍스처 사각형, 겉 레이어인지).

    +z 가 캐릭터 정면, -x 가 캐릭터의 오른쪽, y=0 이 발바닥.
    """
    arm = 3 if model == "slim" else 4
    centers = {
        "head": (0, 28, 0), "body": (0, 18, 0),
        "right_arm": (-4 - arm / 2, 18, 0), "left_arm": (4 + arm / 2, 18, 0),
        "right_leg": (-2, 6, 0), "left_leg": (2, 6, 0),
    }
    out = []
    for p in PARTS:
        w, h, d = size(p, model)
        for layer in LAYERS:
            inf = 0 if layer == "base" else (head_over if p == "head" else body_over)
            X, Y, Z = w / 2 + inf, h / 2 + inf, d / 2 + inf
            shape = {
                "front": ((-X, Y, Z), (2 * X, 0, 0), (0, -2 * Y, 0)),
                "back": ((X, Y, -Z), (-2 * X, 0, 0), (0, -2 * Y, 0)),
                "right": ((-X, Y, -Z), (0, 0, 2 * Z), (0, -2 * Y, 0)),
                "left": ((X, Y, Z), (0, 0, -2 * Z), (0, -2 * Y, 0)),
                "top": ((-X, Y, -Z), (2 * X, 0, 0), (0, 0, 2 * Z)),
                "bottom": ((-X, -Y, -Z), (2 * X, 0, 0), (0, 0, 2 * Z)),
            }
            for f in FACES:
                o, a, b = shape[f]
                o = tuple(i + c for i, c in zip(o, centers[p]))
                out.append((o, a, b, rect(p, layer, f, model), layer == "overlay"))
    return out


# 이름: (좌우 회전, 위아래 회전, 화면 가운데 높이, 화면에 담을 높이)
VIEWS = {
    "front": (0, 0, 16, 36),
    "back": (180, 0, 16, 36),
    "right_side": (90, 0, 16, 36),
    "left_side": (-90, 0, 16, 36),
    "front_angle": (27, 16, 16, 40),
    "back_angle": (-136, 30, 16, 42),
    "face": (0, 0, 28, 12),
    "head_back": (180, 0, 28, 12),
    "head_top": (0, 89, 28, 14),
    "head_angle": (30, 25, 28, 16),
}


def render(tex, model, view, width=300, height=None, overlay=True, bg=(58, 60, 66)):
    """한 각도에서 본 모습. 직교 투영이라 칸 크기가 어디서나 같다."""
    yaw, pitch, mid, span = VIEWS[view]
    height = height or (width if span < 20 else width * 8 // 5)
    y, p = np.radians(yaw), np.radians(pitch)
    ry = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
    rx = np.array([[1, 0, 0], [0, np.cos(p), -np.sin(p)], [0, np.sin(p), np.cos(p)]])
    rot = rx @ ry
    scale = min(height / span, width / (18 if span > 20 else span))
    color = np.empty((height, width, 3), np.uint8)
    color[:] = bg
    depth = np.full((height, width), -1e9)
    for o, a, b, (tx, ty, tw, th), is_over in quads(model):
        if is_over and not overlay:
            continue
        o = rot @ (np.array(o, float) - (0, mid, 0))
        a, b = rot @ np.array(a, float), rot @ np.array(b, float)
        det = a[0] * b[1] - a[1] * b[0]
        if abs(det) < 1e-6:
            continue
        xs = width / 2 + scale * np.array([o[0], o[0] + a[0], o[0] + b[0], o[0] + a[0] + b[0]])
        ys = height / 2 - scale * np.array([o[1], o[1] + a[1], o[1] + b[1], o[1] + a[1] + b[1]])
        x0, x1 = max(0, int(xs.min())), min(width, int(xs.max()) + 2)
        y0, y1 = max(0, int(ys.min())), min(height, int(ys.max()) + 2)
        if x0 >= x1 or y0 >= y1:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        dx, dy = (gx - width / 2) / scale - o[0], (height / 2 - gy) / scale - o[1]
        s, t = (dx * b[1] - dy * b[0]) / det, (dy * a[0] - dx * a[1]) / det
        z = o[2] + s * a[2] + t * b[2]
        ok = (s >= 0) & (s < 1) & (t >= 0) & (t < 1) & (z > depth[y0:y1, x0:x1])
        cell = tex[ty + np.clip((t * th).astype(int), 0, th - 1),
                   tx + np.clip((s * tw).astype(int), 0, tw - 1)]
        ok &= cell[..., 3] > 127
        color[y0:y1, x0:x1][ok] = cell[ok][:, :3]
        depth[y0:y1, x0:x1][ok] = z[ok]
    return color


def sheet(rows):
    """여러 장을 한 장으로 붙인다. rows 는 이미지 목록의 목록."""
    gap = 8
    lines = []
    for row in rows:
        h = max(i.shape[0] for i in row)
        cells = []
        for i in row:
            pad = np.zeros((h, i.shape[1] + gap, 3), np.uint8)
            pad[:i.shape[0], :i.shape[1]] = i
            cells.append(pad)
        lines.append(np.hstack(cells))
        lines.append(np.zeros((gap, lines[-1].shape[1], 3), np.uint8))
    w = max(l.shape[1] for l in lines)
    return np.vstack([np.pad(l, ((0, 0), (0, w - l.shape[1]), (0, 0))) for l in lines])
