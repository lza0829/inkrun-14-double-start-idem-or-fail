"""失败袋：同号连点两次确认，规则=失败。

验收：第二次必须失败并留下失败回执（可核），不得并行第二占用，
占用仍只有第一次；切到幂等档后第二击反过来幂等成功，两档可对调。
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


def test_second_confirm_fails(client):
    set_rule(client, "失败")
    jid = enqueue(client, "失败袋·同号双击")

    first = client.post(f"/api/作业/{jid}/开打")
    second = client.post(f"/api/作业/{jid}/开打")

    assert first.status_code == 200
    assert first.json()["回执"]["result"] == "success"

    # 第二次必须失败，留下失败回执，而不是静默成功
    assert second.status_code == 400
    assert "同号重复确认" in second.json()["detail"]

    recv = receipts_of(client, jid)
    assert recv[0]["result"] == "failed"
    assert recv[0]["duplicate"] == 1
    assert recv[1]["result"] == "success"
    assert recv[1]["duplicate"] == 0

    # 占用仍只有第一次那一笔，失败的第二击没有并行第二占用
    assert_one_occupancy(client, jid, "head-a")
    assert_seam_consistent(client)

    # 第三击依旧失败且每击都留失败回执，可核
    third = client.post(f"/api/作业/{jid}/开打")
    assert third.status_code == 400
    assert receipts_of(client, jid)[0]["result"] == "failed"
    assert_one_occupancy(client, jid, "head-a")


def test_rule_switch_flips_to_idem(client):
    """改口幂等后：第二击幂等回放，不能再按失败处理，两档不串。"""
    set_rule(client, "幂等")
    jid = enqueue(client, "对调袋·改走幂等", head_id="head-b")
    first = client.post(f"/api/作业/{jid}/开打")
    second = client.post(f"/api/作业/{jid}/开打")
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["回执"]["result"] == "idempotent"
    assert all(r["result"] != "failed" for r in receipts_of(client, jid))
    assert_one_occupancy(client, jid, "head-b")
    assert_seam_consistent(client)


if __name__ == "__main__":
    run_standalone(test_second_confirm_fails)
    run_standalone(test_rule_switch_flips_to_idem)
