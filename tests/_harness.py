"""同号双确认验收骨架：独立临时库、TestClient、真 uvicorn 并发服务。

所有验收袋共用本模块，保证每个场景互不污染；DB 会话即 sqlite 连接，
杀会话、并发两笔提交都在这一层造。
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def patch_db(db_path: Path):
    """把 app.db 的库指到本场景专属文件，再补种子。"""
    import app.db as dbmod

    dbmod.DB_PATH = Path(db_path)
    from app.seed import seed_if_empty

    seed_if_empty()


def make_client(tmp_path: str | Path):
    patch_db(Path(tmp_path) / "inkrun.db")
    from fastapi.testclient import TestClient
    from app.main import app

    return TestClient(app)


def boot_server(tmp_path: str | Path):
    """起真 uvicorn（端口 0 自选），供并发两笔提交打后端。返回 (base_url, shutdown)。"""
    patch_db(Path(tmp_path) / "inkrun.db")
    import uvicorn
    from app.main import app

    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]

    def shutdown():
        server.should_exit = True
        thread.join(timeout=5)

    return f"http://127.0.0.1:{port}", shutdown


def enqueue(client, title: str, head_id: str = "head-a", pages: int = 1) -> int:
    r = client.post("/api/作业", json={"title": title, "head_id": head_id, "pages": pages})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def set_rule(client, rule: str):
    r = client.put("/api/策略", json={"dup_confirm_rule": rule})
    assert r.status_code == 200, r.text
    assert r.json()["dup_confirm_rule"] == rule


def held_locks(client):
    return [lk for lk in client.get("/api/独占").json() if lk["held"]]


def receipts_of(client, job_id: int):
    return client.get(f"/api/回执?job_id={job_id}").json()


def assert_one_occupancy(client, job_id: int, head_id: str):
    """占用计数仍为一：恰好一条 held 闩，且只属于本作业本机头。"""
    held = held_locks(client)
    assert len(held) == 1, f"期望仅一笔占用，实得 {held}"
    assert held[0]["job_id"] == job_id
    assert held[0]["head_id"] == head_id
    job = next(j for j in client.get("/api/作业").json() if j["id"] == job_id)
    assert job["status"] == "开打中"
    head = next(h for h in client.get("/api/机头").json() if h["id"] == head_id)
    assert head["state"] == "开打中"


def assert_seam_consistent(client):
    seam = client.get("/api/合缝").json()
    assert seam["一致"], seam["问题"]


def run_standalone(fn):
    import inspect
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        params = inspect.signature(fn).parameters
        arg = make_client(tmp) if "client" in params else tmp
        fn(arg)
    print(f"[ok] {fn.__name__}")
