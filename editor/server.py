"""편집기 서버. 내 컴퓨터(127.0.0.1)에서만 열린다."""

import io
import json
import queue
import sys
import threading
import time
from pathlib import Path

import anthropic
from dotenv import dotenv_values
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from PIL import Image, ImageOps

from . import agent, connector, maker, skin, tips
from .skin import SkinError
from .store import Store

try:
    from . import share               # 공유용 버전에는 없다
except ImportError:
    share = None

HERE = Path(__file__).resolve().parent
ENV = HERE.parent / ".env"
MAX_UPLOAD = 15 * 1024 * 1024
FOREVER = {"Cache-Control": "private, max-age=31536000, immutable"}


def read_key():
    """요청마다 읽으므로 키를 넣은 뒤 다시 켤 필요가 없다."""
    return (dotenv_values(ENV).get("ANTHROPIC_API_KEY") or "").strip()


def make_client():
    key = read_key()
    return anthropic.Anthropic(api_key=key) if key else None


def photo(data):
    """첨부 사진을 적당한 크기의 PNG 로 줄인다."""
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")
    except Exception as e:
        raise SkinError("첨부한 이미지를 읽지 못했어요.") from e
    img.thumbnail((1024, 1024))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "image/png", buf.getvalue()


def create_app(store=None, client_factory=make_client):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    store = store or Store()
    link = connector.Connector(store)

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next):
        # 다른 웹사이트가 이 주소로 몰래 요청을 보내 API 키를 쓰는 것을 막는다
        host = request.headers.get("host", "")
        if host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return JSONResponse({"detail": "이 컴퓨터에서만 열 수 있어요."}, 403)
        origin = request.headers.get("origin")
        # 클로드 연결은 브라우저가 아니라서 Origin 이 없다. 브라우저가 보낸 POST 에는 항상 붙는다
        allowed = origin is None if request.url.path == "/mcp" else origin == f"http://{host}"
        if request.method != "GET" and not allowed:
            return JSONResponse({"detail": "편집기 화면에서만 쓸 수 있어요."}, 403)
        return await call_next(request)

    @app.exception_handler(SkinError)
    async def skin_error(_, e):
        return JSONResponse({"detail": str(e)}, 400)

    def project(pid):
        p = store.get(pid)
        if p is None:
            raise HTTPException(404, "작업을 찾지 못했어요.")
        return p

    def state(p):
        return {k: p.meta[k] for k in ("id", "name", "model", "current", "cost", "refs", "chat", "versions")} \
            | {
            "busy": p.lock.locked(), "rev": p.rev,
            "draft": sum(p.draft.changed.values()) if p.draft else 0}

    async def read(file):
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise SkinError("파일이 너무 커요 (최대 15MB).")
        return data

    def begin(p):
        with p.edit:
            if p.draft:
                raise HTTPException(409, "클로드가 고친 내용이 아직 저장되지 않았어요. 먼저 저장하거나 버려 주세요.")
            if not p.lock.acquire(blocking=False):
                raise HTTPException(409, "아직 작업 중이에요. 끝나면 다시 해 주세요.")

    class exclusive:
        """작업 중인 스킨은 건드리지 못하게 한다."""

        def __init__(self, p):
            self.p = p

        def __enter__(self):
            begin(self.p)

        def __exit__(self, *_):
            self.p.lock.release()

    @app.get("/")
    def index():
        return FileResponse(HERE / "static" / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/static/{name}")
    def static(name: str):
        if name not in ("app.js", "viewer.js", "style.css"):
            raise HTTPException(404)
        return FileResponse(HERE / "static" / name, headers={"Cache-Control": "no-store"})

    @app.get("/api/setup")
    def setup():
        return {"ready": client_factory() is not None, "default": agent.DEFAULT_MODEL,
                "models": [{"id": k, "name": v["name"]} for k, v in agent.MODELS.items()],
                "connect": {"mcpServers": {"skinforge": {
                    "command": sys.executable, "args": [str(HERE / "connect.py")]}}},
                "quads": {f"{m}/{p}": skin.posed_quads(m, p) for m in skin.MODELS for p in skin.POSES}, "recent": store.recent(),
                "references": list(store.library.catalog().values()), "picks": store.picks,
                "bases": [{"id": n, "name": b["name"], "plain": b["plain"]} for n, b in maker.bases().items()],
                "shown": store.shown, "now": time.time()}

    @app.get("/api/live")
    def home_live():
        return {"shown": store.shown, "connected": link.last_call > 0, "library": store.library.rev,
                "tips": store.tips.rev if share else None}

    @app.get("/api/references/{n}.png")
    def reference(n: int):
        return Response(store.library.thumb(n), media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/references")
    def references():
        return {"library": store.library.rev, "references": list(store.library.catalog().values()), "picks": store.picks}

    @app.post("/api/references")
    async def add_references(files: list[UploadFile] = File(...)):
        added, same, bad = 0, 0, []
        for f in files:
            try:
                n = store.library.add(f.filename, await read(f))
                added, same = added + (n is not None), same + (n is None)
            except SkinError:
                bad.append(f.filename)
        return {"added": added, "same": same, "bad": bad, **references()}

    @app.post("/api/references/{n}/remove")
    def remove_reference(n: int):
        store.library.remove(n)
        store.pick({k: v for k, v in store.picks.items() if v != n})
        return references()

    if share:                            # 공유용 버전에서는 클로드만 요령을 쓰고 화면에는 나오지 않는다
        def tips_state():
            return store.tips.state() | {"unpublished": share.new_tips(store.tips) if share and share.ready() else None}

        @app.get("/api/tips")
        def get_tips():
            return tips_state()

        @app.post("/api/tips/publish")
        def publish_tips(expected: str = Form(...)):
            if not share or not share.ready():
                raise SkinError("공개 저장소가 연결돼 있지 않아요.")
            share.publish(store.tips, expected=json.loads(expected))
            return tips_state()

        @app.get("/api/tips/export")
        def export_tips():
            return Response(tips.pack([t["text"] for t in store.tips.listed() if t["mine"]]), media_type="application/json",
                            headers={"Content-Disposition": 'attachment; filename="skinforge-tips.json"', "Cache-Control": "no-store"})

        @app.post("/api/tips/import")
        async def import_tips(file: UploadFile = File(...)):
            return {"new": store.tips.receive(await read(file)), **tips_state()}

        @app.post("/api/tips/remove")
        def remove_tip(tip: str = Form(...)):
            store.tips.remove(tip)
            return tips_state()

        @app.post("/api/tips/decide")
        def decide_tip(tip: str = Form(...), use: bool = Form(...)):
            store.tips.decide(tip, use)
            return tips_state()

    @app.post("/api/picks")
    def set_picks(base: int = Form(0), top: int = Form(0), bottom: int = Form(0), hair: int = Form(0)):
        picks = {"base": base, "top": top, "bottom": bottom, "hair": hair}
        return store.pick({k: v for k, v in picks.items() if v})

    @app.post("/api/skins")
    async def upload(file: UploadFile = File(...)):
        return state(store.create(file.filename, await read(file)))

    @app.get("/api/skins/{pid}")
    def get(pid: str):
        return state(project(pid))

    @app.get("/api/skins/{pid}/v/{n}.png")
    def version(pid: str, n: int):
        return FileResponse(project(pid).path(n), media_type="image/png", headers=FOREVER)

    @app.get("/api/skins/{pid}/v/{n}/thumb.png")
    def thumb(pid: str, n: int, model: str = "slim"):
        p = project(pid)
        model = model if model in skin.MODELS else p.meta["model"]
        img = skin.render(p.texture(n), model, "front_angle", 108, 168)
        return Response(skin.png(img), media_type="image/png", headers=FOREVER)

    @app.get("/api/skins/{pid}/draft.png")
    def draft(pid: str):
        p = project(pid)
        with p.edit:
            tex = p.draft.tex.copy() if p.draft else p.texture()
        return Response(skin.png(tex), media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/skins/{pid}/live")
    def live(pid: str):
        p = project(pid)
        store.active = store.active or pid       # 편집기를 다시 켰을 때
        now = time.time()
        act = p.activity
        return {"rev": p.rev, "shown": store.shown, "connected": link.last_call > 0,
                "activity": act and {"text": act["text"], "ago": now - act["time"]}}

    @app.post("/api/skins/{pid}/active")
    def set_active(pid: str):
        project(pid)
        store.active = pid
        return {"ok": True}

    @app.post("/api/skins/{pid}/draft")
    def finish_draft(pid: str, action: str = Form(...)):
        p = project(pid)
        if action not in ("save", "discard"):
            raise SkinError("저장하거나 버리기만 할 수 있어요.")
        with p.edit:
            if p.draft and action == "save":
                p.save_draft("클로드에서 고침")
            p.draft = None
            p.rev += 1
        return state(p)

    @app.post("/api/skins/{pid}/refs")
    async def add_ref(pid: str, file: UploadFile = File(...)):
        p, data = project(pid), await read(file)
        with p.edit:
            if p.lock.locked():
                raise HTTPException(409, "아직 작업 중이에요. 끝나면 다시 해 주세요.")
            p.add_reference(file.filename, data)
        return state(p)

    @app.get("/mcp")
    def mcp_stream():
        return Response(status_code=405, headers={"Allow": "POST"})

    @app.post("/mcp")
    async def mcp(request: Request):
        try:
            msg = await request.json()
        except ValueError:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, 400)
        reply = await run_in_threadpool(connector.handle, msg, link.call)
        return Response(status_code=202) if reply is None else JSONResponse(reply)

    @app.post("/api/skins/{pid}/current")
    def set_current(pid: str, n: int = Form(...)):
        p = project(pid)
        with exclusive(p):
            p.path(n)
            p.meta["current"] = n
            p.save()
        return state(p)

    @app.post("/api/skins/{pid}/model")
    def set_model(pid: str, model: str = Form(...)):
        p = project(pid)
        if model not in skin.MODELS:
            raise SkinError("팔 두께는 slim이나 wide만 돼요.")
        with exclusive(p):
            p.meta["model"] = model
            p.meta["seen"] = None
            p.save()
        return state(p)

    @app.post("/api/skins/{pid}/stop")
    def stop(pid: str):
        project(pid).stop.set()
        return {"ok": True}

    @app.post("/api/skins/{pid}/chat")
    async def chat(pid: str, text: str = Form(...), model: str = Form(agent.DEFAULT_MODEL),
                   files: list[UploadFile] = File(default=[])):
        p = project(pid)
        text = text.strip()
        if not text:
            raise SkinError("무엇을 바꿀지 적어 주세요.")
        if model not in agent.MODELS:
            raise SkinError("모르는 모델이에요.")
        client = client_factory()
        if client is None:
            raise HTTPException(400, ".env에 ANTHROPIC_API_KEY를 먼저 넣어 주세요.")
        if len(files) > 4:
            raise SkinError("파일은 한 번에 4개까지 붙일 수 있어요.")
        uploads = [(f.filename, await read(f)) for f in files]
        photos, skins = [], []
        for name, data in uploads:
            try:
                skin.load(data)
                skins.append((name, data))
            except SkinError:
                photos.append(photo(data))
        begin(p)
        p.stop.clear()
        events = queue.Queue()
        # 브라우저를 닫아도 끝까지 작업하고 저장하도록 따로 돌린다
        threading.Thread(target=work, args=(p, client, model, text, photos, skins,
                                            [n for n, _ in uploads], events.put), daemon=True).start()

        def lines():
            while (e := events.get()) is not None:
                yield json.dumps(e, ensure_ascii=False) + "\n"
        return StreamingResponse(lines(), media_type="application/x-ndjson")

    def work(p, client, model, text, photos, skins, names, put):
        spent = 0.0

        def emit(e):
            nonlocal spent
            if e["type"] == "cost":
                spent += e["usd"]
            put(e)

        answer = {"role": "assistant"}
        try:
            notes = []
            for name, data in skins:
                notes.append(f"[Just attached reference skin {p.add_reference(name, data)}: {name}]")
            ws = p.workspace()
            show = p.meta["seen"] != p.current
            if show and p.meta["seen"]:
                notes.append(f"[The person switched to version v{p.current} since your last answer.]")
            msg = agent.opening(text, ws, p.current, show, photos, notes)
            history, reply = agent.run_turn(client, model, p.history, msg, ws, emit, p.stop.is_set)
            answer["text"] = reply
            if ws.changed:
                answer["version"] = p.add_version(ws.tex, text, sum(ws.changed.values()))
            p.meta["seen"] = p.current
            p.save_history(history)
        except agent.Stopped:
            answer |= {"text": "멈췄어요. 스킨은 요청하기 전 그대로예요.", "error": True}
        except Exception as e:
            known = str(e) if isinstance(e, (agent.TurnError, SkinError)) else agent.explain(e)
            if known is None:
                import traceback
                traceback.print_exc()
                known = "작업하다가 오류가 났어요. 실행 창의 내용을 확인해 주세요."
            answer |= {"text": known + " 스킨은 요청하기 전 그대로예요.", "error": True}
        try:
            answer["cost"] = spent
            p.meta["cost"] += spent
            p.meta["chat"] += [{"role": "user", "text": text, "files": names}, answer]
            p.save()
        finally:
            p.lock.release()
            put({"type": "done", "state": state(p)})
            put(None)

    return app
