"""클로드 앱에서 스킨을 고치게 해 주는 연결(MCP). API 키 없이 각자의 클로드로 쓴다.

요청 사이에 고친 내용은 draft 로 남아 편집기 화면에 바로 보이고, save_version 을 불러야 새 버전이 된다.
"""

import copy
import time

from . import agent, maker, skin, tips
from .skin import SkinError
from .tools import TOOLS, Workspace, image_block

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
EMPTY = ("This copy of SkinForge has no reference skins yet. Make the skin without them: call make_skin with top 0 and hair 0 and "
         "draw the outfit and hair yourself. The person can add their own skins on the page with '내 스킨 추가'.")
READ_ONLY = {"open_skin", "find_references", "study_references", "read_faces", "look"}

INSTRUCTIONS = """\
SkinForge makes Minecraft skins from a description or a photo, and edits the skin that is open on the person's SkinForge page, which shows \
every edit live in 3D.
To make a new skin, first break the look into its elements (hair, face, neckline, top, bottom, shoes, add-ons) and decide \
what each one needs: shape, length, layer, how it opens or ends. Work from those, not from the name of the outfit: a uniform, a \
dress and a hanbok are only different combinations of them, and the best model for a collar may be in another kind of outfit. \
Then call find_references to look for a fitting outfit, call it again with show "hair" for the hair and face, then call make_skin \
with the numbers you chose, preferring a head whose overlay is sparse. That lays them over the base skin. Then draw everything that still differs from the photo or \
the description yourself. Nothing has to be open first. The SkinForge page starts and opens by itself.
For each edit request: call open_skin first, edit with the drawing tools, check with look (compare on), then call \
save_version once. Edits are only a draft until save_version. open_skin returns the full guide to skin coordinates."""

GUIDE = f"""\
You edit the skin that is open on the person's SkinForge page. They see each edit there in 3D as you make it.

{agent.GUIDE}
Finishing
- Pass the skin_id from open_skin to every tool. Call open_skin again at the start of each new request, because the \
person can open another skin or go back to an older version on the page.
- When the request is done and checked, call save_version once. If you decide not to keep the edits, call discard_draft.
- Reference skins are added on the SkinForge page. Photos can be attached to this chat.
- When the person corrects the result, or is clearly pleased with a particular way of drawing, and the lesson would help \
with other skins too, call learn_tip once after saving. Skip it for wishes about this one skin.
- Answer in the person's language, in one to three short sentences: what changed and where, in everyday words, without \
coordinates or tool names. Do not claim a result you have not looked at."""

SCRATCH = """
There was no reference for the outfit or the hair, so draw it from nothing. Work from large to small: first the base layer \
of the whole outfit and hair with draw_cells, all six faces of every part; then hems, collar, folds and hair strands in \
three or four close shades; then the overlay for a few raised strands of hair, the skirt, collar and cuffs. Look after each step."""

MADE = """\
The new skin is open on the person's page. It is the base skin with the reference pixels laid over it: a starting point, \
not the finished skin. Now draw the rest yourself. The rule to change only what was asked is for later edits; on this new \
skin, change whatever makes it better.
0. Before drawing hair, a face or clothes, call study_references on two or three references that are well drawn in the \
way you need, even when their colour or outfit differs, and work out how they do it: how wide and long the strands are, \
where light and dark sit, which cells are raised, how the outline is broken, where eyes and blush go. Then draw with \
that method in the new colours. Do not draw from memory, and do not trust your first attempt: put your result next to \
them and redraw what looks flatter, boxier or busier than theirs.
1. Compare the picture with the photo, or with what the person described, one area at a time: hair outline, fringe, parting \
and length; eyes and brows; neckline, collar, front closure, sleeves and hem; pattern and prints; shoes; accessories. \
Write yourself a short list of everything that differs.
2. Draw each item with the drawing tools, using read_faces for exact cells. Copying a detail from another reference with \
copy_from is fine too.
3. Clean up what the overlay left behind: hair of the other character still lying on the clothes, cells in the wrong \
colour, a head overlay filled nearly all over although it is only hair, accessories nobody asked for, clothes tinted like skin, a sleeve or hem that stops at an edge.
4. Look at front, back, both sides and the face up close. Repeat from 1 until nothing important differs, then call \
save_version once.
Decide what each cell shows (hair, jacket, shirt, skirt, skin) from its colour and what it is connected to, never from its \
height alone: hair ends, a jacket hem and a skirt often share the same rows. Read the faces first, then draw only on the \
cells that belong to the thing you are changing.
Keep the drawn shading of the references: use recolor, not a flat fill, when only a colour is wrong. New areas need two to \
four shades like the parts around them."""

_ID = {"type": "string", "description": "The skin_id from open_skin."}
_ELEMENTS = {"type": "array", "items": {"type": "string", "enum": list(tips.ELEMENTS)}, "description":
             "The elements this request touches, judged from what is really there and not from the kind of outfit. Only the "
             "lessons for these are returned. " + "; ".join(f"{k} = {v}" for k, v in tips.ELEMENTS.items())}


def _tool(name, description, props=None, required=()):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": props or {}, "required": list(required), "additionalProperties": False}}


def _tools():
    out = [_tool("open_skin", "Start here for every request about a Minecraft skin. Returns the skin that is open on the "
                              "person's SkinForge page: a picture, its skin_id, versions, references and the editing guide. "
                              "To make a new skin, use make_skin instead.",
                 {"name": {"type": "string", "description":
                           "Only to switch to another skin the person worked on before: part of its name."},
                  "elements": dict(_ELEMENTS)})]
    out.append(_tool("make_skin",
                     "Start a new skin: lays the clothes of one reference and the hair and face of another over the "
                     "base skin, cell by cell with their drawn shading, and changes the colours. Choose the references "
                     "first by looking at the pictures from find_references, by shape rather than colour, because "
                     "colours can be changed here. First list the elements the look is made of. With a photo or picture in this chat, look at it yourself and match it, "
                     "ignoring the background. With words only, follow them and choose the rest so the whole look "
                     "fits; if they gave no idea of the look at all, first ask one short question. Then you draw "
                     "the details yourself. The new skin opens on the page and no existing skin is changed.",
                     {"name": {"type": "string", "description": "A short name for the skin, in the person's language."},
                      "references": {"type": "object", "additionalProperties": False, "description":
                                     "Numbers from find_references. What the person picked on the page is used instead of "
                                     "yours, and is listed by find_references.",
                                     "properties": {
                                         "base": {"type": "integer", "description":
                                                  "The base skin underneath. Leave out unless the person named one or the "
                                                  "skin tone needs another. " + "; ".join(
                                                      f"{n} {b['name']}" for n, b in maker.bases().items())
                                                  + ". Any reference number also works."},
                                         "top": {"type": "integer", "description":
                                                 "The outfit: its top, and its bottom and shoes too unless bottom is given. "
                                                 "Leave out to keep the clothes of the base skin."},
                                         "bottom": {"type": "integer", "description":
                                                    "Only when the bottom and shoes should come from another reference."},
                                         "hair": {"type": "integer", "description":
                                                  "Hair, face and head accessories. Leave out to keep those of the base skin."}}},
                      "colors": {"type": "object", "additionalProperties": False, "description":
                                 "Main colour of each part as seen in the light, only for parts whose reference has another "
                                 "colour. The shading is kept.",
                                 "properties": {k: dict(maker.COLOR) for k in maker.COLORS}},
                      "elements": dict(_ELEMENTS),
                      "ignore_picks": {"type": "boolean", "description":
                                       "true only when the person asked in this chat for other references than those they "
                                       "picked on the page."}},
                     ["name", "references"]))
    out.append(_tool("find_references", "Show SkinForge's own reference skins as numbered pictures, front and back. Use it "
                                        "before make_skin, and when the person asks to see references. Prefer the person's own "
                                        "references when they fit as well. For the outfit, prefer one whose front is not covered by long hair.",
                     {"words": {"type": "string", "description": "Korean words for the clothes, such as '교복 치마'. Empty lists all."},
                      "show": {"type": "string", "enum": ["outfit", "hair"], "description":
                               "hair shows every different head up close, 60 per page, and ignores words."},
                      "untagged": {"type": "boolean", "description":
                                   "true lists only the person's own references that have no keywords yet."},
                      "page": {"type": "integer", "description": "From 1. Outfits are shown 24 per page."}}))
    out.append(_tool("study_references",
                     "See how well-drawn reference skins are made: large pictures and the exact cells of the head or the clothes. "
                     "Use it before you draw or redraw hair, a face or an outfit, on a new skin or in an edit, to learn the "
                     "method and apply it in other colours.",
                     {"ids": {"type": "array", "items": {"type": "integer"}, "minItems": 1, "maxItems": 3,
                              "description": "Numbers from find_references."},
                      "part": {"type": "string", "enum": ["head", "clothes"]}}, ["ids", "part"]))
    out.append(_tool("tag_references",
                     "Save keywords for the person's own reference skins, so they can be found and matched to photos. "
                     "Use it when the person asks to add keywords to the references they added: call find_references with "
                     "untagged on, look at each picture, tag all of that page in one call, and repeat until none are left. "
                     "Calling it again for the same id replaces its keywords.",
                     {"items": {"type": "array", "items": {
                         "type": "object", "properties": {"id": {"type": "integer"}, **maker.TAGS},
                         "required": ["id", *maker.TAGS], "additionalProperties": False}}}, ["items"]))
    out.append(_tool("learn_tip",
                     "Keep one general lesson about drawing Minecraft skins, learned from the person's correction or praise, so "
                     "later skins start better. File it under the element it is about, and describe the shape that makes it "
                     "true (a top that opens in front, a pleated skirt), never the kind of outfit or character, so that it "
                     "helps every skin with that element. Write what to do and where. The person may share "
                     "their tips with others, so leave out names, anything about a real person or their photo, and copies of a "
                     "skin's cells. If an earlier tip for the element says nearly the same, write one sentence that covers both and "
                     "replace it, instead of adding another.",
                     {"tip": {"type": "string", "description": "One sentence in the person's language, at most 240 characters."},
                      "replaces": {"type": "string", "description": "The id of the tip to replace, such as t3 or s1a2b3c."},
                      "element": {"type": "string", "enum": list(tips.ELEMENTS), "description":
                                  "; ".join(f"{k} = {v}" for k, v in tips.ELEMENTS.items())}}, ["tip", "element"]))
    for t in TOOLS:
        schema = copy.deepcopy(t["input_schema"])
        schema["properties"] = {"skin_id": _ID, **schema["properties"]}
        schema["required"] = ["skin_id", *schema["required"]]
        out.append({"name": t["name"], "description": t["description"], "inputSchema": schema})
    out.append(_tool("save_version", "Save the edits made so far as a new version. Call once, when the request is finished "
                                     "and checked. Earlier versions are kept.",
                     {"skin_id": _ID, "label": {"type": "string", "description":
                      "What the person asked for, in their language, at most 40 characters. Shown in the version list."},
                      "full_head_overlay": {"type": "boolean", "description":
                                            "true only when a hat or hood covers the head, or the person asked for hair "
                                            "that fills the overlay."}},
                     ["skin_id", "label"]))
    out.append(_tool("discard_draft", "Throw away the edits made since the last saved version.", {"skin_id": _ID}, ["skin_id"]))
    for t in out:
        t["annotations"] = {"readOnlyHint": t["name"] in READ_ONLY, "destructiveHint": t["name"] == "discard_draft",
                            "openWorldHint": False}
    return out


LIST = _tools()
NAMES = {t["name"] for t in LIST}


class Connector:
    def __init__(self, store):
        self.store = store
        self.last_call = 0.0

    def call(self, name, args):
        """도구를 실행해 MCP tools/call 결과를 돌려준다."""
        self.last_call = time.time()
        args = dict(args) if isinstance(args, dict) else {}
        try:
            if name == "open_skin":
                content, failed = self._open(str(args.get("name") or "").strip(), _elements(args)), False
            elif name == "make_skin":
                content, failed = self._make(args), False
            elif name == "find_references":
                content, failed = self._find(args), False
            elif name == "study_references":
                content, failed = self._study(args), False
            elif name == "learn_tip":
                book = self.store.tips
                done = book.learn(args.get("tip"), args.get("replaces") or None, args.get("element") or tips.COMMON)
                content, failed = "This tip is already known.", False
                if done:
                    near = book.same_element(book.data["mine"][done])
                    content = f"Kept as {done}." + (" Other tips for this element, in case one says nearly the same and "
                                                    "should be merged:" + near if near else "")
            elif name == "tag_references":
                done = self.store.library.tag(args.get("items"))
                content = f"Saved keywords for {done}. {len(self.store.library.untagged())} still have none."
                failed = False
            else:
                p = self.store.get(str(args.pop("skin_id", "")))
                if p is None:
                    raise SkinError("unknown skin_id. Call open_skin first.")
                with p.edit:
                    if p.lock.locked():
                        raise SkinError("the page is working on this skin right now. Try again in a moment.")
                    p.activity = {"text": agent.STATUS.get(name, "작업하는 중"), "time": time.time()}
                    content, failed = self._run(p, name, args)
                    p.rev += 1
        except SkinError as e:
            content, failed = f"Error: {e}", True
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        return {"content": [_block(b) for b in content], "isError": failed}

    def _open(self, name, elements=None):
        if name:
            self._switch(name)
        p = self.store.get(self.store.active or "")
        if p is None:
            names = ", ".join(r["name"] for r in self.store.recent()) or "none"
            raise SkinError("no skin is open. To make a new one, call make_skin. To continue an earlier one, call "
                            f"open_skin with its name. Recent skins, newest first: {names}. A skin file has to be opened "
                            "by the person on the page, http://127.0.0.1:7870.")
        with p.edit:
            ws = p.draft or p.workspace()
            views = ["front", "back", "front_angle", "back_angle"]
            img = skin.sheet([[skin.render(ws.tex, ws.model, v) for v in views]])
            lines = [f"skin_id: {p.meta['id']}", f"name: {p.meta['name']}", f"arms: {ws.model}",
                     f"current version: v{p.current}", "versions:"]
            lines += [f"  v{v['n']}: {v['label']}" for v in p.meta["versions"][-20:]]
            lines += [f"reference {r['id']}: {r['name']}" for r in p.meta["refs"]]
            if p.draft:
                lines.append("There are unsaved edits, included in the picture. Continue them if they belong to this "
                             "request. If not, ask the person whether to save or discard them.")
        return [image_block(skin.png(img)), {"type": "text", "text": "\n".join(lines) + f"\nPicture: {', '.join(views)}."},
                {"type": "text", "text": GUIDE + self.store.tips.for_claude(elements)}]

    def _switch(self, name):
        found = [r for r in self.store.recent(200) if name.lower() in r["name"].lower()]
        exact = [r for r in found if r["name"].lower() == name.lower()]
        if not found:
            names = ", ".join(r["name"] for r in self.store.recent()) or "none"
            raise SkinError(f"no skin called {name}. Recent skins, newest first: {names}.")
        if len({r["name"] for r in found}) > 1 and not exact:
            raise SkinError("more than one skin matches: " + ", ".join(r["name"] for r in found[:12]) + ". Ask which one.")
        self.store.show((exact or found)[0]["id"])

    def _make(self, args):
        asked, elements = args.get("references") or {}, _elements(args)
        if not isinstance(asked, dict):
            raise SkinError("references must be an object.")
        picks = {} if args.get("ignore_picks") is True else self.store.picks
        refs = {**asked, **picks}
        data, model, notes = self.store.library.make(refs, args.get("colors"))
        name = str(args.get("name") or "").strip().replace("/", " ").replace("\\", " ") or "새 스킨"
        p = self.store.create(name + ".png", data, "새로 만든 스킨")
        p.meta["model"] = model
        p.save()
        slots = {}
        for slot, n in refs.items():
            if n:
                slots.setdefault(n, []).append(slot + (" (picked on the page)" if slot in picks else ""))
        lines = []
        for n, used in slots.items():
            ref = p.add_reference(f"레퍼런스 {n}.png", skin.png(self.store.library.texture(n)))
            lines.append(f"{ref} is reference {n}, used for: {', '.join(used)}")
        self.store.show(p.meta["id"])
        ws = p.workspace()
        views = ["front", "back", "front_angle", "back_angle"]
        img = skin.sheet([[skin.render(ws.tex, ws.model, v) for v in views]])
        if skin.head_cover(ws.tex) > skin.HELMET:
            notes.append("The head overlay of this hair is filled nearly all over. Unless it is a hat or hood, move the hair to "
                         "the base layer and clear most of the overlay.")
        text = "\n".join([f"skin_id: {p.meta['id']}", f"arms: {ws.model}", *lines, *notes,
                          f"Picture: {', '.join(views)}.", "", MADE + ("" if refs.get("top") and refs.get("hair") or refs.get("base") and
                                                                 not maker.bases().get(refs["base"], {}).get("plain") else SCRATCH)])
        return [image_block(skin.png(img)), {"type": "text", "text": text}, {"type": "text", "text": GUIDE + self.store.tips.for_claude(elements)}]

    def _find(self, args):
        page = args.get("page", 1)
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise SkinError("page must be 1 or more.")
        lib = self.store.library
        if not lib.catalog():
            return EMPTY
        picks = ", ".join(f"{k}={v}" for k, v in self.store.picks.items()) or "none"
        if args.get("show") == "hair":
            found = lib.heads()
            shown = found[(page - 1) * 60:page * 60]
            text = f"{len(found)} different heads, page {page} of {-(-len(found) // 60)}. Picked on the page: {picks}."
            if not shown:
                return text + " Nothing on this page."
            thick = [str(n) for n in shown if skin.head_cover(lib.texture(n)) > skin.HELMET]
            if thick:
                text += " Overlay filled nearly all over, so choose another unless the person wants it: " + ", ".join(thick) + "."
            return [image_block(skin.png(lib.contact_sheet(shown, 8, True))), {"type": "text", "text": text}]
        found = lib.untagged() if args.get("untagged") is True else lib.find(str(args.get("words") or ""))
        shown = found[(page - 1) * 24:page * 24]
        lines = [f"{len(found)} found, page {page} of {max(1, -(-len(found) // 24))}. Picked on the page: {picks}."]
        if not shown:
            return "\n".join(lines + ["Nothing here. Try fewer or simpler words, or leave words empty."])
        for r in shown:
            own = f" [the person's own: {r['name']}]" if r["mine"] else ""
            lines.append(f"{r['id']}: " + (f"{r['top']} / {r['bottom']} ({r['gender']})" if r["tagged"] else "no keywords yet")
                         + own)
        waiting = len(lib.untagged())
        if waiting:
            lines.append(f"{waiting} of the person's own references have no keywords yet, so searching by words "
                         "does not find them. If the person asked for keywords, look at each picture and call tag_references.")
        return [image_block(skin.png(lib.contact_sheet([r["id"] for r in shown]))),
                {"type": "text", "text": "\n".join(lines)}]

    def _study(self, args):
        ids, part = args.get("ids"), args.get("part")
        lib = self.store.library
        if not lib.catalog():
            return EMPTY
        if not isinstance(ids, list) or not 1 <= len(ids) <= 3 or part not in ("head", "clothes"):
            raise SkinError("give one to three ids, and head or clothes as part.")
        for n in ids:
            if isinstance(n, bool) or not isinstance(n, int) or n not in lib.catalog():
                raise SkinError(f"there is no reference {n}.")
        head = part == "head"
        views = ("face", "head_angle", "head_back") if head else ("front", "back", "front_angle")
        parts = (("head", ("front", "right", "back", "top")),) if head else (("body", ("front", "right")), ("right_arm", ("front",)),
                                                                             ("right_leg", ("front", "right")))
        rows, text = [], [f"One row per reference: {', '.join(map(str, ids))}. Views: {', '.join(views)}."]
        for n in ids:
            tex = lib.texture(n)
            model = skin.guess_model(tex)
            rows.append([skin.render(tex, model, v, 260, 260 if head else 400) for v in views])
            cells, _ = Workspace(tex, model).run("read_faces", {"targets": [
                {"part": p, "layer": layer, "face": f} for p, faces in parts for layer in skin.LAYERS for f in faces]})
            text.append(f"Reference {n}\n{cells}")
        return [image_block(skin.png(skin.sheet(rows))), {"type": "text", "text": "\n\n".join(text)}]

    def _run(self, p, name, args):
        if name == "save_version":
            if not p.draft:
                raise SkinError("there are no edits to save.")
            if args.get("full_head_overlay") is not True and skin.head_cover(p.draft.tex) > skin.HELMET >= skin.head_cover(p.texture()):
                raise SkinError("not saved: the head overlay is filled nearly all over, which looks like a thick helmet, and "
                                "the person does not want that. Move the hair to the base layer, clear most of the "
                                "overlay so only a few strands stay raised, look again, then save. For a hat or hood, or if "
                                "the person asked for it, save with full_head_overlay true.")
            label = str(args.get("label") or "").strip() or "클로드에서 고침"
            return f"Saved as v{p.save_draft(label)}. The page now shows it.", False
        if name == "discard_draft":
            p.draft = None
            return f"Discarded. The skin is back to v{p.current}.", False
        ws = p.draft or p.workspace()
        ws.references = p.references()
        content, failed = ws.run(name, args)
        p.draft = ws if ws.changed else None
        return content, failed


def _elements(args):
    asked = args.get("elements") or []
    if not isinstance(asked, list) or not all(e in tips.ELEMENTS for e in asked):
        raise SkinError(f"elements can only have: {', '.join(tips.ELEMENTS)}.")
    return asked


def _block(b):
    if b["type"] == "image":
        return {"type": "image", "data": b["source"]["data"], "mimeType": b["source"]["media_type"]}
    return b


def handle(msg, call):
    """JSON-RPC 메시지 하나를 처리한다. 답이 필요 없으면 None."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        if isinstance(msg, dict) and "id" in msg and ("result" in msg or "error" in msg):
            return None
        return _error(None, -32600, "Invalid request")
    if "id" not in msg:
        return None
    method, params = msg["method"], msg.get("params")
    params = params if isinstance(params, dict) else {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "skinforge", "title": "스킨포지", "version": "0.1.0"},
                  "instructions": INSTRUCTIONS}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": LIST}
    elif method == "tools/call":
        if params.get("name") not in NAMES:
            return _error(msg["id"], -32602, "Unknown tool")
        result = call(params["name"], params.get("arguments"))
    else:
        return _error(msg["id"], -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": msg["id"], "result": result}


def _error(i, code, text):
    return {"jsonrpc": "2.0", "id": i, "error": {"code": code, "message": text}}
