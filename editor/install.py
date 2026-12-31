"""클로드 앱 설정에 스킨포지 연결을 넣는다. 원래 설정은 그대로 두고 백업을 남긴다: python -m editor.install"""

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "claude_desktop_config.json"


def folders():
    """클로드 앱이 설정을 두는 곳. 설치 방식에 따라 다르다."""
    local, roaming = (Path(os.environ[k]) if os.environ.get(k) else None for k in ("LOCALAPPDATA", "APPDATA"))
    out = []
    if local:
        out += [p for p in sorted((local / "Claude-Data").glob("claude_*")) if p.is_dir()]
        out += [p for p in sorted((local / "Packages").glob("Claude_*/LocalCache/Roaming/Claude")) if p.is_dir()]
    if roaming and (roaming / "Claude").is_dir():
        out.append(roaming / "Claude")
    return out


def connect(folder, entry):
    """'added', 'same', 'updated' 를 돌려준다. 읽을 수 없는 설정이면 ValueError 를 내고 아무것도 바꾸지 않는다."""
    path = Path(folder) / NAME
    before = path.read_bytes() if path.exists() else b""
    data = json.loads(before.decode("utf-8-sig")) if before.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.setdefault("mcpServers", {}), dict):
        raise ValueError("unexpected settings")
    had = data["mcpServers"].get("skinforge")
    if had == entry:
        return "same"
    data["mcpServers"]["skinforge"] = entry
    if before:
        (path.parent / time.strftime("claude_desktop_config.backup-%Y%m%d-%H%M%S.json")).write_bytes(before)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, path)
    return "updated" if had else "added"


def main():
    found = folders()
    if not found:
        print("클로드 앱을 찾지 못했어요. https://claude.ai/download 에서 설치하고 한 번 켠 뒤 다시 실행해 주세요.")
        return 1
    entry = {"command": sys.executable, "args": [str(HERE / "connect.py")]}
    # 옛 폴더가 남아 있을 수 있어서, 설정 파일이 있는 첫 폴더를 쓴다
    folder = next((f for f in found if (f / NAME).exists()), found[0])
    try:
        done = connect(folder, entry)
    except (OSError, ValueError):
        print(f"클로드 앱 설정을 읽지 못해서 바꾸지 않았어요: {folder / NAME}\n편집기 화면의 안내대로 직접 연결해 주세요.")
        return 1
    print("클로드 앱에 이미 연결돼 있어요." if done == "same" else "클로드 앱에 연결했어요. 원래 설정은 그대로 두고 백업도 남겼어요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
