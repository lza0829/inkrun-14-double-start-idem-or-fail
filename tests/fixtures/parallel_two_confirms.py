"""夹具：两次提交真正并发打到后端（真 uvicorn + 双线程同发）。

不得出现第三态双开：既不能两笔都按首次成功落两道闩，也不能两笔都失败。
幂等档必得 {success, idempotent}；失败档必得 {success 200, failed 400}；
两档下 held 闩都恰好一笔，且只属于该作业该机头。
"""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from _harness import (  # noqa: E402
    assert_seam_consistent,
    boot_server,
    held_locks,
)


def _parallel_case(base_url: str, rule: str, head: str):
    with httpx.Client(base_url=base_url, timeout=10) as http:
        http.put("/api/策略", json={"dup_confirm_rule": rule})
        jid = http.post(
            "/api/作业", json={"title": f"并发双击·{rule}", "head_id": head, "pages": 1}
        ).json()["id"]

        barrier = threading.Barrier(2)
        results: list[httpx.Response] = []
        lock = threading.Lock()

        def hit():
            barrier.wait()
            r = http.post(f"/api/作业/{jid}/开打")
            with lock:
                results.append(r)

        threads = [threading.Thread(target=hit) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)
        assert len(results) == 2

        codes = sorted(r.status_code for r in results)
        recv = http.get(f"/api/回执?job_id={jid}").json()
        results_kinds = sorted(r.json()["回执"]["result"] for r in results if r.status_code == 200)

        if rule == "幂等":
            assert codes == [200, 200]
            assert results_kinds == ["idempotent", "success"]
        else:
            assert codes == [200, 400]
            assert results_kinds == ["success"]

        # 成功回执恰好一张；失败档另有一张可核失败回执
        assert [r["result"] for r in recv].count("success") == 1
        if rule == "失败":
            assert recv[0]["result"] == "failed" and recv[0]["duplicate"] == 1

        held = held_locks(http)
        mine = [lk for lk in held if lk["job_id"] == jid]
        assert len(mine) == 1, f"并发双击后本作业不得双开，实得 {mine}"
        assert mine[0]["head_id"] == head
        assert_seam_consistent(http)


def test_parallel_two_confirms(server):
    _parallel_case(server, "幂等", "head-a")
    _parallel_case(server, "失败", "head-b")


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base_url, shutdown = boot_server(tmp)
        try:
            _parallel_case(base_url, "幂等", "head-a")
            _parallel_case(base_url, "失败", "head-b")
        finally:
            shutdown()
    print("[ok] parallel_two_confirms")
