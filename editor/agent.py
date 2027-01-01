"""Claude 에게 요청을 보내고, 도구 호출을 스킨에 적용한다."""

import anthropic

from . import skin
from .tools import TOOLS, image_block

# 100만 토큰당 달러: (입력, 출력, 캐시 읽기). 캐시 쓰기는 입력의 1.25배.
MODELS = {
    "claude-opus-5-6": {"name": "Opus 5.6", "price": (4.0, 20.0, 0.20)},
    "claude-sonnet-5-6": {"name": "Sonnet 5.6", "price": (2.0, 10.0, 0.10)},
}
DEFAULT_MODEL = "claude-opus-5-6"
MAX_ROUNDS = 30
MAX_TOKENS = 32000

INTRO = """\
You edit Minecraft skins for one person, who describes changes in Korean and sees the result in a 3D viewer next to \
this chat. You work on the pixels with the tools.

"""

# 클로드 앱 연결(connector.py)에서도 같이 쓴다
GUIDE = """\
How a skin is built
- Six boxes: head 8x8x8, body 8x12x4, arms 4x12x4 (3 wide on slim skins), legs 4x12x4. Each has a base layer and a \
slightly larger overlay layer over it. An opaque overlay cell hides the base cell under it.
- Face coordinates start at the top-left of the face as seen from outside, x to the right and y down. On the top face, \
the bottom row touches the front of the box; on the bottom face, the bottom row also touches the front.
- "right" and "left" in part and face names are the character's own. Seen from the front, right_arm is on the left of \
the picture. The person usually means left and right as they see the picture from the front.
- On a side face, the character's front is at the right edge of the "right" face and at the left edge of the "left" face.
- Hats, hair volume, hoods, scarves, skirts and boots often live on the overlay. Look at both layers before deciding \
where something is.

How to work
- Read the faces involved first. The colours already in the skin are the best source for new shades.
- Change only what was asked. The person compares versions closely and notices any other cell that moved, including the \
face, skin tone and accessories.
- Carry a change around the box: a hem, sleeve, belt or pattern that shows on the front should meet itself on the sides \
and back at the same height. Take both arms or both legs together unless one was named.
- Shade like the rest of the skin, usually two to four close shades per colour with the light in the middle and darker \
edges. Avoid hard outlines and single stray cells.
- Faces are tiny. One cell is a big change there, so move or recolour as few cells as possible.
- Hair: paint all of it, with its shading, on the base layer of the head. Keep the overlay for a few raised strands: \
fringe tips, side locks, uneven ends, a tuft or two. Leave at least half of each head face clear there. A head overlay \
filled all over looks like a thick helmet; do that only for a hat or hood, or when the person asks for it.
- Hair looks real when it is built from vertical strands one or two cells wide, in three or four close shades, that differ in \
length, with the tips and the edges between strands a shade darker. Break the outline: leave the top one or two overlay \
rows and their corners empty and let the lower ends stop at different heights. Avoid one light patch in the middle, a \
flat bottom edge, and a chequered top.
- A face that works: a dark lash line of two cells on the fifth row of the head front, then two rows of eye with white \
on the outside and the iris inside, its upper cell darker; blush on the outer cells of the bottom row; two cells of bare skin \
between the eyes. No mouth unless it was asked for. Let the fringe end in uneven tips just above the lashes.
- Clothes: one accent at the neck, kept two to four cells wide, one front line and two buttons are enough. Keep pleats and \
folds in shades of the garment itself; a pattern colour goes in one or two thin lines, not on every fold.
- The bottom of the body and the tops of the legs show when the legs swing. They take the colours of the body's lowest row \
and the legs' top row by themselves when a version is saved, so do not paint them unless the person asks for that.
- To make a line look thin or pressed in, clear the overlay cells along it and paint the line on the base layer, so the \
raised cells on both sides stand above it.
- After editing, look at every side you touched with compare on, and fix what looks off before answering.
- When the request can be read in more than one way, choose the most natural reading, do it, and say in one sentence \
what you assumed. Ask first only when the person has to supply something, such as a missing reference file.
- When they want an earlier look back, use copy_from with that version.
"""

SYSTEM = INTRO + GUIDE + """
Your answer
- Reply in Korean, in one to three short sentences of plain text without markdown: what changed and where. Mention \
anything you could not do. The person does not see the tools, the coordinates or the part names, so describe places in \
everyday words. Do not claim a result you have not looked at.
"""


class Stopped(Exception):
    """사용자가 멈췄다."""


class TurnError(Exception):
    """화면에 그대로 보여줄 오류."""


def cost(usage, model):
    """이 응답의 대략적인 비용(달러)."""
    def one(u, name):
        inp, out, read = MODELS.get(name, MODELS[DEFAULT_MODEL])["price"]
        get = lambda k: getattr(u, k, None) or 0
        return (get("input_tokens") * inp + get("output_tokens") * out
                + get("cache_read_input_tokens") * read
                + get("cache_creation_input_tokens") * inp * 1.25) / 1e6
    # 거절 후 다른 모델이 이어받으면 시도마다 따로 청구된다
    tries = getattr(usage, "iterations", None)
    if tries:
        return sum(one(t, getattr(t, "model", None) or model) for t in tries)
    return one(usage, model)


def echo(content):
    """응답을 대화 기록에 넣을 모양으로 바꾼다.

    중간에 다른 모델이 이어받았다면, 그 앞의 생각과 도구 호출은 빼야 다음 요청이 받아들여진다.
    """
    blocks = [b.to_dict() for b in content]
    last = max((i for i, b in enumerate(blocks) if b["type"] == "fallback"), default=-1)
    return [b for i, b in enumerate(blocks) if i > last or b["type"] in ("text", "fallback")]


def opening(text, ws, version, show_skin, photos=(), notes=()):
    """사용자 메시지에 지금 스킨의 상태를 붙인다."""
    content = []
    info = [f"[Current skin: version v{version}, {ws.model} arms.]", *notes]
    if ws.references:
        info.append(f"[Reference skins available: {', '.join(ws.references)}.]")
    if show_skin:
        views = ["front", "back", "front_angle", "back_angle"]
        content.append(image_block(skin.png(skin.sheet([[skin.render(ws.tex, ws.model, v) for v in views]]))))
        info.append(f"[The picture shows the current skin: {', '.join(views)}.]")
    for media_type, data in photos:
        content.append(image_block(data, media_type))
    if photos:
        info.append(f"[The last {len(photos)} picture(s) were attached by the person as reference.]")
    content.append({"type": "text", "text": "\n".join(info) + "\n\n" + text})
    return {"role": "user", "content": content}


def run_turn(client, model, history, message, ws, emit, stopped):
    """한 번의 요청을 끝까지 처리한다.

    성공하면 (새 대화 기록, 답변)을 돌려준다. history 는 바꾸지 않으므로,
    오류나 멈춤이 나면 부른 쪽에서 이번 요청을 통째로 버리면 된다.
    """
    messages = [*history, message]
    for _ in range(MAX_ROUNDS):
        if stopped():
            raise Stopped
        with client.beta.messages.stream(
            model=model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            tools=TOOLS,
            messages=messages,
            output_config={"effort": "medium"},
            cache_control={"type": "ephemeral"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            for event in stream:
                if stopped():
                    raise Stopped
                if event.type == "content_block_start" and event.content_block.type == "thinking":
                    emit({"type": "status", "text": "생각하는 중"})
            response = stream.get_final_message()
        emit({"type": "cost", "usd": cost(response.usage, response.model)})

        reason = response.stop_reason
        if reason == "refusal":
            raise TurnError("Claude가 이 요청은 처리하지 않겠다고 했어요. 다른 말로 다시 부탁해 주세요.")
        if reason == "max_tokens":
            raise TurnError("답이 너무 길어져서 중간에 끊겼어요. 요청을 조금 나눠서 해 주세요.")
        if reason not in ("end_turn", "tool_use", "stop_sequence"):
            raise TurnError(f"예상하지 못한 이유로 멈췄어요 ({reason}). 다시 시도해 주세요.")

        messages.append({"role": "assistant", "content": echo(response.content)})
        if reason != "tool_use":
            text = "\n".join(b.text for b in response.content if b.type == "text").strip()
            return messages, text or "다 했어요."

        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            emit({"type": "status", "text": STATUS.get(block.name, "작업하는 중")})
            content, failed = ws.run(block.name, block.input)
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": content, "is_error": failed})
        messages.append({"role": "user", "content": results})
    # 여기까지 고친 것은 살리고, 다음 요청에서 이어갈 수 있게 한다
    return messages, "손볼 곳이 많아서 여기까지 하고 멈췄어요. 이어서 하려면 '계속해 줘'라고 해 주세요."


STATUS = {
    "read_faces": "스킨 살펴보는 중", "look": "3D로 확인하는 중", "draw_cells": "픽셀 칠하는 중",
    "fill_rect": "픽셀 칠하는 중", "recolor": "색 바꾸는 중", "copy_from": "다른 스킨에서 가져오는 중",
    "mirror_limb": "반대쪽에 맞추는 중", "save_version": "버전으로 저장했어요", "discard_draft": "고친 내용을 버렸어요",
}


def explain(e):
    """API 오류를 사용자에게 보여줄 말로 바꾼다."""
    if isinstance(e, anthropic.AuthenticationError):
        return "API 키가 맞지 않아요. .env의 ANTHROPIC_API_KEY를 확인해 주세요."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "이 API 키로는 이 모델을 쓸 수 없어요."
    if isinstance(e, anthropic.RateLimitError):
        return "요청이 너무 많아요. 잠시 뒤에 다시 해 주세요."
    if isinstance(e, anthropic.APIConnectionError):
        return "Claude에 연결하지 못했어요. 인터넷 연결을 확인해 주세요."
    if isinstance(e, anthropic.APIStatusError):
        if "credit balance" in str(e.message):
            return "API 크레딧이 부족해요. Claude Console의 Billing에서 확인해 주세요."
        if e.status_code >= 500:
            return "Claude 서버가 바빠요. 잠시 뒤에 다시 해 주세요."
        return f"Claude가 요청을 받지 않았어요: {e.message}"
    return None
