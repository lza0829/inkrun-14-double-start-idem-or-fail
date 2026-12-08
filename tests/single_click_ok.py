"""单次对照：只点一次确认，两档下都应一次成功、一笔占用、一张成功回执。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _harness import (  # noqa: E402
    assert_one_occupancy,
    assert_seam_consistent,
    enqueue,
    receipts_of,
    run_standalone,
    set_rule,
)


def _single_click(client, rule, head):
    set_rule(client, rule)
    jid = enqueue(client, f"单次对照·{rule}", head_id=head)
    r = client.post(f"/api/作业/{jid}/开打")
    assert r.status_code == 200
    assert r.json()["幂等"] is False
    assert r.json()["回执"]["result"] == "success"
    assert r.json()["回执"]["duplicate"] == 0
    recv = receipts_of(client, jid)
    assert len(recv) == 1
    assert_one_occupancy(client, jid, head)
    assert_seam_consistent(client)


def test_single_click_ok_idem(client):
    _single_click(client, "幂等", "head-a")


def test_single_click_ok_fail(client):
    _single_click(client, "失败", "head-b")


if __name__ == "__main__":
    run_standalone(test_single_click_ok_idem)
    run_standalone(test_single_click_ok_fail)
