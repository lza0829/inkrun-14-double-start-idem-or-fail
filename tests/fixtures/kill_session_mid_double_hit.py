"""夹具：确认席双击进行到一半杀会话（DB 连接即会话），不得留下双占用。

场景：同号第二击已发出、但被另一持写锁的会话堵在 BEGIN IMMEDIATE 外；
此时杀掉持锁会话（未提交即回滚），第二击随后必须只走出幂等/失败两态之一，
库里不能出现残闩、双占用或对不上的回执。
"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _harness import (  # noqa: E402
    assert_one_occupancy,
    assert_seam_consistent,
    enqueue,
    make_client,
    receipts_of,
    run_standalone,
    set_rule,
)


def _kill_mid_double_hit(tmp: str, rule: str):
    client = make_client(tmp)
    set_rule(client, rule)
    jid = enqueue(client, f"杀会话·{rule}")
    first = client.post(f"/api/作业/{jid}/开打")
    assert first.status_code == 200

    import app.db as dbmod

    blocker = dbmod.connect()
    blocker.execute("BEGIN IMMEDIATE")  # 持写锁，模拟第二击前方的未决会话

    outcome = {}

    def second_hit():
        outcome["resp"] = client.post(f"/api/作业/{jid}/开打")

    th = threading.Thread(target=second_hit)
    th.start()
    time.sleep(0.3)
    assert th.is_alive(), "第二击应被堵在写锁外，还没拿到会话"

    blocker.rollback()  # 杀会话：未提交的全部回滚
    blocker.close()
    th.join(timeout=10)
    assert not th.is_alive()
    resp = outcome["resp"]

    if rule == "幂等":
        assert resp.status_code == 200
        assert resp.json()["回执"]["result"] == "idempotent"
    else:
        assert resp.status_code == 400
        assert receipts_of(client, jid)[0]["result"] == "failed"

    # 被杀会话没留残闩/残回执，占用仍只一笔，合缝对得上
    assert_one_occupancy(client, jid, "head-a")
    assert_seam_consistent(client)
    success = [r for r in receipts_of(client, jid) if r["result"] == "success"]
    assert len(success) == 1


def test_kill_session_mid_double_hit_idem(tmp_path):
    _kill_mid_double_hit(str(tmp_path), "幂等")


def test_kill_session_mid_double_hit_fail(tmp_path):
    _kill_mid_double_hit(str(tmp_path / "fail"), "失败")


if __name__ == "__main__":
    run_standalone(lambda tmp: _kill_mid_double_hit(tmp, "幂等"))
    run_standalone(lambda tmp: _kill_mid_double_hit(str(Path(tmp) / "fail"), "失败"))
