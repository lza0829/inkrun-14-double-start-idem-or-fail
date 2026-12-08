"""幂等袋：同号连点两次确认。

验收：第二次幂等回放（idempotent 回执可核），最终只有一笔占用；
改口到失败档后同号第二击必须反过来失败（两档可对调，不允许永远只幂等）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _harness import (  # noqa: E402
    assert_one_occupancy,
    assert_seam_consistent,
    enqueue,
    receipts_of,
    run_standalone,
    set_rule,
)


def test_idem_one_lock(client):
    set_rule(client, "幂等")
    jid = enqueue(client, "幂等袋·同号双击")

    first = client.post(f"/api/作业/{jid}/开打")
    second = client.post(f"/api/作业/{jid}/开打")

    assert first.status_code == 200
    assert first.json()["回执"]["result"] == "success"
    assert first.json()["回执"]["duplicate"] == 0
    assert first.json()["幂等"] is False

    # 第二次幂等：HTTP 仍是 200，回放原确认，不新落闩
    assert second.status_code == 200
    assert second.json()["幂等"] is True
    assert second.json()["回执"]["result"] == "idempotent"
    assert second.json()["回执"]["duplicate"] == 1
    assert second.json()["作业"]["id"] == jid

    recv = receipts_of(client, jid)
    results = [r["result"] for r in recv]
    assert results.count("success") == 1
    assert results.count("idempotent") == 1
    assert not any(r["result"] == "failed" for r in recv)

    # 最终只有一笔占用，计数为一，合缝（回执↔占用↔机头态）对得上
    assert_one_occupancy(client, jid, "head-a")
    assert_seam_consistent(client)


def test_rule_switch_flips_to_fail(client):
    """改口后再对 double-hit-yi：失败档下第二击必须失败，两档不能串。"""
    set_rule(client, "失败")
    jid = enqueue(client, "对调袋·改走失败", head_id="head-b")

    first = client.post(f"/api/作业/{jid}/开打")
    second = client.post(f"/api/作业/{jid}/开打")

    assert first.status_code == 200
    assert second.status_code == 400
    recv = receipts_of(client, jid)
    assert [r["result"] for r in recv][0] == "failed"  # 最新一条在前
    assert recv[0]["duplicate"] == 1
    assert_one_occupancy(client, jid, "head-b")
    assert_seam_consistent(client)


def test_other_policy_saves_keep_dup_rule(client):
    """取消/卡纸/重排队页保存策略不带规则字段时，不得把确认席选的档冲回默认。"""
    set_rule(client, "失败")
    r = client.put(
        "/api/策略",
        json={
            "exclusive_mode": "独占开打",
            "jam_fate": "卡纸挂起",
            "cancel_releases": False,
            "requeue_front": False,
        },
    )
    assert r.status_code == 200
    assert r.json()["dup_confirm_rule"] == "失败"
    jid = enqueue(client, "保档·双击", head_id="head-b")
    client.post(f"/api/作业/{jid}/开打")
    second = client.post(f"/api/作业/{jid}/开打")
    assert second.status_code == 400


if __name__ == "__main__":
    run_standalone(test_idem_one_lock)
    run_standalone(test_rule_switch_flips_to_fail)
    run_standalone(test_other_policy_saves_keep_dup_rule)
