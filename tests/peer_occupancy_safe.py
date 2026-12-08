"""邻机对照：乙的占用禁被甲连点带走；不同作业抢同一机头由独占闩拦截。

本回执口只管同号双确认，邻机/他作业不在幂等或失败回执里开口子。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _harness import (  # noqa: E402
    assert_seam_consistent,
    enqueue,
    held_locks,
    receipts_of,
    run_standalone,
    set_rule,
)


def test_peer_occupancy_safe(client):
    set_rule(client, "幂等")
    # 作业甲占 head-a，作业乙占 head-b，各占各的
    jia = enqueue(client, "邻机·甲", head_id="head-a")
    yi = enqueue(client, "邻机·乙", head_id="head-b")
    assert client.post(f"/api/作业/{jia}/开打").status_code == 200
    assert client.post(f"/api/作业/{yi}/开打").status_code == 200

    # 甲在自己确认席连点：只动甲的回执与闩，乙的占用原样不动
    for _ in range(2):
        r = client.post(f"/api/作业/{jia}/开打")
        assert r.status_code == 200
    held = {lk["head_id"]: lk["job_id"] for lk in held_locks(client)}
    assert held == {"head-a": jia, "head-b": yi}

    # 甲没有任何乙机头的回执；乙仍只一笔占用
    assert all(r["head_id"] == "head-a" for r in receipts_of(client, jia))
    assert len(receipts_of(client, yi)) == 1
    assert_seam_consistent(client)


def test_other_job_contending_same_head_rejected(client):
    """不同作业抢同一机头：不走同号回执，独占闩直接拒绝第二作业。"""
    set_rule(client, "失败")
    first = enqueue(client, "抢闩·先到", head_id="head-a")
    other = enqueue(client, "抢闩·后到", head_id="head-a")
    assert client.post(f"/api/作业/{first}/开打").status_code == 200
    r = client.post(f"/api/作业/{other}/开打")
    assert r.status_code == 400
    assert "独占" in r.json()["detail"]
    # 后到作业没有任何回执（它不是同号双确认，进不了回执口）
    assert receipts_of(client, other) == []
    held = held_locks(client)
    assert len(held) == 1 and held[0]["job_id"] == first
    assert_seam_consistent(client)


if __name__ == "__main__":
    run_standalone(test_peer_occupancy_safe)
    run_standalone(test_other_job_contending_same_head_rejected)
