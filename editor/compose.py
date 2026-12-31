"""기본 스킨 위에 레퍼런스의 옷과 머리를 그려진 칸 그대로 덮는다. 색은 명암을 살린 채 바꾼다."""

import colorsys

import numpy as np

from . import skin
from .skin import FACES, PARTS, face_view

ARMS, LEGS = ("right_arm", "left_arm"), ("right_leg", "left_leg")
SIDES = ("front", "back", "right", "left")


def _cells(tex, model, parts, layers=("base", "overlay"), faces=FACES, rows=slice(None)):
    """이 부위들이 차지하는 칸 중 비어 있지 않은 칸."""
    mask = np.zeros((64, 64), bool)
    for p in parts:
        for l in layers:
            for f in faces:
                face_view(mask, p, l, f, model)[rows] = True
    return mask & (tex[..., 3] > 127)


def _wrap(model):
    """몸통 네 면을 옆으로 이어 펴고 그 아래에 다리를 붙인 24x24 칸의 텍스처 좌표 (레이어, 줄, 칸, [y, x]).

    면이나 레이어가 달라도 실제로 붙어 있는 칸을 이웃으로 볼 수 있다. 오른쪽 끝은 왼쪽 끝과 이어진다.
    """
    grid = np.stack(np.mgrid[:64, :64], -1)
    get = lambda p, l, f: face_view(grid, p, l, f, model)
    out = []
    for l in ("base", "overlay"):
        body = np.hstack([get("body", l, f) for f in ("right", "front", "left", "back")])
        legs = np.hstack([get(p, l, f) for p, f in (
            ("right_leg", "right"), ("right_leg", "front"), ("left_leg", "front"),
            ("left_leg", "left"), ("left_leg", "back"), ("right_leg", "back"))])
        out.append(np.vstack([body, legs]))
    return np.stack(out)


def _spread(seen, allowed):
    """_wrap 모양에서 seen 과 맞닿아 이어지는 allowed 칸. 겹친 두 레이어도 맞닿은 것으로 본다."""
    seen = seen & allowed
    while True:
        grow = seen | seen[::-1] | np.roll(seen, 1, 2) | np.roll(seen, -1, 2)
        grow[:, 1:] |= seen[:, :-1]
        grow[:, :-1] |= seen[:, 1:]
        grow &= allowed
        if (grow == seen).all():
            return seen
        seen = grow


def _near(tex, palette, limit):
    if not len(palette):
        return np.zeros((64, 64), bool)
    d = tex[..., None, :3].astype(int) - np.asarray(palette, int)
    return np.sqrt((d ** 2).sum(-1)).min(-1) <= limit


def _lab(rgb):
    """밝기는 덜 보고 색조를 더 보는 색 좌표. 그늘진 칸도 같은 천으로 묶기 위해서다."""
    c = np.asarray(rgb, float) / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[.4124, .2126, .0193], [.3576, .7152, .1192], [.1805, .0722, .9505]]) / (.9505, 1, 1.089)
    f = np.where(xyz > .008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([(116 * f[..., 1] - 16) * .45, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _main(tex, mask, radius, grow=True):
    """가장 넓게 쓰인 색과 그 명암을 이루는 칸."""
    if not mask.any():
        return mask
    lab = _lab(tex[..., :3])
    points = lab[mask]
    near = (np.linalg.norm(points[:, None] - points[None], axis=-1) < radius * .6).sum(1)
    center = np.median(points[np.linalg.norm(points - points[near.argmax()], axis=-1) < radius * .6], axis=0)
    core = mask & (np.linalg.norm(lab - center, axis=-1) < radius)
    if not grow:
        return core
    # 밝은 결이나 짙은 그늘처럼 색이 조금씩 이어지는 칸도 같은 재료로 본다
    wide = mask & (np.linalg.norm(lab - center, axis=-1) < radius * 2)
    while True:
        more = wide & ~core
        if not more.any():
            return core
        shades = np.unique(lab[core].round(1), axis=0)
        near = np.linalg.norm(lab[more][:, None] - shades[None], axis=-1).min(1) < 4.5
        if not near.any():
            return core
        core[tuple(np.argwhere(more)[near].T)] = True


def _hue(rgb):
    """칸마다 (색조, 채도)."""
    c = np.asarray(rgb, float) / 255
    top, low = c.max(-1), c.min(-1)
    d = np.where(top > low, top - low, 1)
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    h = np.where(top == r, (g - b) / d % 6, np.where(top == g, (b - r) / d + 2, (r - g) / d + 4)) / 6
    return h, (top - low) / np.maximum(top, 1e-6)


class Parts:
    """레퍼런스 한 장에서 살, 머리카락, 옷을 나눈 것."""

    def __init__(self, tex):
        self.tex, self.model = tex, skin.guess_model(tex)
        face = _cells(tex, self.model, ["head"], ["base"], ["front"], slice(4, 8))
        hands = _cells(tex, self.model, ARMS, ["base"], ["bottom"])
        rgb = tex[..., :3].astype(int)
        # 살색은 빨강 > 초록 > 파랑 순서다. 없으면(회색 얼굴 등) 얼굴에서 가장 넓은 색을 쓴다
        fleshy = (rgb[..., 0] > rgb[..., 1] + 3) & (rgb[..., 1] >= rgb[..., 2] - 6) & (rgb[..., 0] > 70)
        # 손끝도 같이 본다. 얼굴에는 갈색 앞머리나 눈 테두리가 살색처럼 섞여 있다
        real = (face & fleshy).sum() > 6
        tone = _main(tex, (face | hands) & fleshy if real else face, 9, False)
        hand = hands & fleshy & (np.linalg.norm(_lab(rgb) - np.median(_lab(rgb)[tone], axis=0), axis=-1) < 22)
        self.skin_colors = np.unique(tex[tone | hand][:, :3], axis=0)
        flesh = _near(tex, self.skin_colors, 9)
        scalp = _cells(tex, self.model, ["head"], faces=["back", "top"]) & ~flesh
        sides = _cells(tex, self.model, ["head"], faces=["back", "top", "right", "left"]) & ~flesh
        core = _main(tex, scalp, 20)
        if core.any():
            core = _main(tex, sides | core, 20) if (_main(tex, sides | core, 20) & core).any() else core
        if core.any():                        # 색조가 같은 밝은 결과 짙은 그늘도 머리카락이다
            hue, vivid = _hue(rgb)
            if np.median(vivid[core]) > .22:
                mid = np.angle(np.exp(2j * np.pi * hue[core]).sum()) / (2 * np.pi)
                core |= sides & (np.abs((hue - mid + .5) % 1 - .5) < .05) & (vivid > .12)
        self.hair_colors = np.unique(tex[core][:, :3], axis=0)
        head = _cells(tex, self.model, ["head"])
        hairy = _near(tex, self.hair_colors, 12) & ~flesh
        arms = _cells(tex, self.model, ARMS) & ~flesh
        # 머리와 옷이 같은 색이면 어디까지가 머리인지 알 수 없다
        self.mixed = bool(arms.any() and (arms & hairy).sum() > .5 * arms.sum())
        self.hair = head & hairy
        self.hairy = hairy & (tex[..., 3] > 127) & (not self.mixed)
        self.long = np.zeros((64, 64), bool) if self.mixed else self._hanging(hairy)
        body = _cells(tex, self.model, PARTS[1:])
        bare = _cells(tex, self.model, PARTS[1:], ["base"]) & flesh & ~self.long
        trunk = _cells(tex, self.model, ["body"], ["base"])
        if not real:                          # 탈이나 동물 얼굴이면 어디가 맨살인지 알 수 없다
            bare[:] = False
        elif (bare & trunk).sum() > .45 * max(trunk.sum(), 1):     # 살색과 비슷한 옷이다
            bare &= ~trunk
        self.flesh = bare | (_cells(tex, self.model, ["head"], ["base"]) & flesh)
        self.clothes = body & ~self.flesh & ~self.long

    def _hanging(self, hairy):
        """어깨에서 이어져 내려온 머리카락. 앞뒤와 두 레이어를 이어서 보므로 떨어져 그려진 머리끝도 찾는다."""
        out = np.zeros((64, 64), bool)
        at = tuple(np.moveaxis(_wrap(self.model), -1, 0))
        solid = self.tex[..., 3] > 127
        m = (hairy & solid)[at]
        m[0, 12:] = m[1, 18:] = False      # 다리에서는 겉 레이어로 덮인 머리끝만 본다
        # 머리색과 비슷한 치마나 바지는 다리부터 이어져 있으므로 머리카락에서 뺀다
        legs = _main(self.tex, _cells(self.tex, self.model, LEGS, rows=slice(0, 6)) & ~_near(self.tex, self.skin_colors, 9), 26)
        if legs.any():
            same = (solid & _near(self.tex, np.unique(self.tex[legs][:, :3], axis=0), 9))[at]
            m &= ~self._rising(same)
            m[:, 12:] &= ~same[:, 12:]
        seed = np.zeros_like(m)
        seed[:, :3] = True
        seen = _spread(seed, m)
        if seen.sum() >= 4:
            out[at] = seen
        return out

    @staticmethod
    def _rising(same):
        """_wrap 모양에서 다리부터 몸통으로 이어진 같은 천. 가슴까지 끊기지 않고 올라가는 줄은 윗옷이라 뺀다."""
        chest = np.zeros_like(same)
        chest[:, 5] = same[:, 5]
        for y in range(6, 12):
            chest[:, y] = chest[:, y - 1] & same[:, y]
        same = same & ~chest
        same[:, :6] = False
        seed = np.zeros_like(same)
        seed[:, 11:13] = True
        return _spread(seed, same)

    def lower(self):
        """몸통까지 올라온 하의 칸과, 그중 머리카락에 가리지 않고 실제로 그려진 칸.

        높이로 자르지 않고, 다리의 하의와 같은 재료이면서 다리부터 이어진 칸만 고른다.
        """
        out = np.zeros((64, 64), bool)
        legs = _main(self.tex, self.clothes & _cells(self.tex, self.model, LEGS, rows=slice(0, 6)), 26)
        if not legs.any():
            return out, out
        drawn = out.copy()
        at = tuple(np.moveaxis(_wrap(self.model), -1, 0))
        cloth, hidden = (self.clothes & ~self.hairy)[at], (self.long | self.hairy)[at]
        m = self._rising((self.clothes & _near(self.tex, np.unique(self.tex[legs][:, :3], axis=0), 9))[at])
        m[:, 12:] = False
        # 체크무늬나 단추처럼 위아래 또는 양옆이 하의인 칸도 하의다
        above, below = np.zeros_like(m), np.zeros_like(m)
        above[:, 1:], below[:, :-1] = m[:, :-1], m[:, 1:]
        below[:, 11] = True
        m |= cloth & (above & below | np.roll(m, 1, 2) & np.roll(m, -1, 2))
        drawn[at] = m
        # 머리카락에 가린 칸은 보이는 줄의 허리 높이를 따른다
        seen = m.any(0)
        tops = [seen[:, x].argmax() for x in range(24) if seen[:, x].any()]
        if tops:
            m[0, int(np.median(tops)):12] |= hidden.any(0)[int(np.median(tops)):12]
        out[at] = m
        return out, drawn


def recolor(tex, mask, rgb):
    """그려진 명암과 색조 변화를 살린 채 평균색을 rgb 로 옮긴다."""
    if not mask.any():
        return
    hls = np.array([colorsys.rgb_to_hls(*c) for c in tex[mask][:, :3] / 255.])
    h, l, s = colorsys.rgb_to_hls(*(np.asarray(rgb) / 255.))
    light = hls[:, 1] - hls[:, 1].mean()
    spread = light.std()
    if spread > 1e-3:
        light *= np.clip(spread, .035, .085) / spread
        light *= min(1, (1 - l) / max(light.max(), 1e-6) if l > .8 else 1, l / max(-light.min(), 1e-6))
    angle = np.angle(np.exp(2j * np.pi * hls[:, 0]).dot(hls[:, 2]) + 1e-9) / (2 * np.pi)
    turn = (hls[:, 0] - angle + .5) % 1 - .5
    hue = h + np.clip(turn, -.06, .06) * (hls[:, 2] > .12)
    sat = s * np.clip(hls[:, 2] / max(hls[:, 2].mean(), .05), .75, 1.25)
    new = [colorsys.hls_to_rgb(a % 1, min(max(l + b, 0), 1), min(c, 1)) for a, b, c in zip(hue, light, sat)]
    tex[mask, :3] = (np.array(new) * 255).round().astype(np.uint8)


def _copy(dst, src, mask):
    dst[mask] = src[mask]


def _erase(tex, mask, model):
    """몸통과 다리에서 mask 칸을 걷어낸다. 안쪽 레이어는 가까운 다른 칸의 색으로 메운다."""
    for part in ("body", *LEGS):
        for f in SIDES:
            m = face_view(mask, part, "overlay", f, model)
            face_view(tex, part, "overlay", f, model)[m] = 0
            m = face_view(mask, part, "base", f, model)
            v = face_view(tex, part, "base", f, model)
            free = np.argwhere(~m)
            if len(free):
                for y, x in np.argwhere(m):      # 같은 줄에서 먼저 찾고, 없으면 가까운 줄에서 찾는다
                    v[y, x] = v[tuple(free[(np.abs(free[:, 0] - y) * 100 + np.abs(free[:, 1] - x)).argmin()])]


def compose(base, outfit=None, hair=None, bottom=None, colors=None):
    """(스킨, 팔 모양, 알려 줄 점) 을 돌려준다. 모두 스킨 텍스처이고, 없는 것은 기본 스킨의 것을 그대로 둔다."""
    colors, notes = colors or {}, []
    ground = Parts(base)
    outfit, hair = base if outfit is None else outfit, base if hair is None else hair
    top, hd = Parts(outfit), Parts(hair)
    model, tex = top.model, outfit.copy()
    _erase(tex, top.long, model)
    if outfit is not base:
        guessed = [f for f in SIDES if face_view(top.long, "body", "base", f, model).sum() > 8]
        if guessed:
            notes.append(f"Long hair covered the outfit in its reference, so the clothes on the body {' and '.join(guessed)} "
                         "were filled in by guess. Draw that part again: collar, front closure, tie, hem.")
    if top.mixed and outfit is not base:
        notes.append("In the outfit reference the hair and clothes have the same colour, so some of its hair may be left "
                     "on the clothes.")
    flesh, clothes = top.flesh.copy(), top.clothes | top.long & (tex[..., 3] > 127)
    lower = _cells(tex, model, LEGS)
    if bottom is not None:
        low = Parts(bottom)
        mine, (theirs, drawn) = top.lower()[0], low.lower()
        _erase(tex, mine & ~theirs, model)       # 새 하의가 덮지 않는 자리에 원래 하의가 남지 않게 한다
        clean = bottom.copy()
        body = _cells(np.full_like(tex, 255), low.model, ["body"])
        _erase(clean, body & ~drawn | low.long if drawn.any() else low.long, low.model)    # 가려진 칸은 하의 색으로 메운다
        # 새 하의 위에는 윗옷 자락만 남기고 원래 벨트나 장식은 걷어낸다
        hem = _main(tex, top.clothes & _cells(tex, model, ["body", *ARMS]) & ~mine, 26)
        for f in SIDES:
            over = face_view(theirs, "body", "base", f, model) & ~face_view(hem, "body", "overlay", f, model)
            face_view(tex, "body", "overlay", f, model)[over] = 0
        region = theirs.copy()                   # 몸통에서는 하의인 칸만 가져온다
        for l in ("base", "overlay"):
            for p in LEGS:
                for f in FACES:
                    face_view(region, p, l, f, model)[...] = True
        tex[region] = clean[region]
        flesh = np.where(region, low.flesh, flesh)
        clothes = np.where(region, low.clothes | low.long, clothes) & (tex[..., 3] > 127)
        lower = region & (tex[..., 3] > 127)
    # 머리와 얼굴은 두 겹 모두 통째로
    head = np.zeros((64, 64), bool)
    for l in ("base", "overlay"):
        for f in FACES:
            face_view(head, "head", l, f, model)[...] = True
    tex[head] = hair[head]

    goal = colors.get("skin")
    if goal is None and ground.flesh.any():
        goal = np.median(base[ground.flesh & head if (ground.flesh & head).any() else ground.flesh][:, :3], axis=0)
    if goal is not None:
        recolor(tex, flesh & ~head & ~lower, goal)
        recolor(tex, flesh & lower, goal)
        if colors.get("skin") or hair is not base:
            recolor(tex, hd.flesh & head, goal)

    legs = _cells(tex, model, LEGS)
    shoes = _main(tex, clothes & _cells(tex, model, LEGS, faces=[*SIDES], rows=slice(10, None)), 26)
    if shoes.any():
        shoes = clothes & legs & _near(tex, np.unique(tex[shoes][:, :3], axis=0), 9) & \
            (_cells(tex, model, LEGS, rows=slice(8, None)) | _cells(tex, model, LEGS, faces=["bottom"]))
    trousers = _main(tex, clothes & _cells(tex, model, LEGS, rows=slice(0, 6)) & ~shoes, 26)
    shirt = _main(tex, clothes & _cells(tex, model, ["body", *ARMS]) & ~lower, 26)
    if trousers.any() and bottom is None:       # 허리까지 이어진 하의
        shades = np.unique(tex[trousers][:, :3], axis=0)
        waist = clothes & _cells(tex, model, ["body"], rows=slice(7, None)) & _near(tex, shades, 9)
        if (waist & shirt).sum() < .5 * max(waist.sum(), 1):
            trousers |= waist
    elif bottom is not None:
        trousers = _main(tex, clothes & lower & ~shoes, 26)
    for name, mask in (("shoes", shoes), ("bottom", trousers), ("top", shirt & ~trousers)):
        if colors.get(name):
            recolor(tex, mask, colors[name])

    # 어깨 아래로 내려온 머리는 겉 레이어에 올린다
    strands = np.zeros((64, 64), bool)
    for f in SIDES:
        for l in ("base", "overlay"):
            m = face_view(hd.long, "body", l, f, hd.model)
            face_view(tex, "body", "overlay", f, model)[m] = face_view(hair, "body", l, f, hd.model)[m]
            face_view(strands, "body", "overlay", f, model)[m] = True
    if hd.mixed and hair is not base:
        notes.append("In the hair reference the hair and clothes have the same colour, so hair below the shoulders was not "
                     "brought over.")
    if colors.get("hair"):
        recolor(tex, hd.hair | strands, colors["hair"])
    if colors.get("eyes"):
        rgb = hair[..., :3].astype(float)
        wide = rgb.max(-1) - rgb.min(-1)
        blush = (rgb[..., 0] > 200) & (rgb[..., 0] >= rgb[..., 2]) & (rgb.min(-1) > 120) & (rgb[..., 1] < rgb[..., 0] - 15)
        eye = _cells(hair, model, ["head"], faces=["front"], rows=slice(3, 7)) & ~hd.hair & ~hd.flesh & (wide > 35) & ~blush
        if eye.any():
            recolor(tex, eye, colors["eyes"])
        else:
            notes.append("The eye colour could not be told apart from the rest of the face, so the eyes were not recoloured.")
    return tex, model, notes
