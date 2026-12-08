from __future__ import annotations
from app.db import db, rows, one, log

DUP_RULES = ("幂等", "失败")


def _idem_key(job_id: int, rnd: int) -> str:
    return f"start:{job_id}:r{rnd}"


def list_heads():
    with db() as con:
        return rows(con, "SELECT * FROM heads ORDER BY id")


def list_jobs():
    with db() as con:
        return rows(con, "SELECT * FROM jobs ORDER BY queue_pos, id")


def list_locks():
    with db() as con:
        return rows(
            con,
            """SELECT l.head_id, l.job_id, l.held, l.since, h.name AS head_name, h.state AS head_state
               FROM locks l JOIN heads h ON h.id = l.head_id ORDER BY l.head_id""",
        )


def get_paper():
    with db() as con:
        return one(con, "SELECT * FROM paper_path WHERE id = 1")


def get_policy():
    with db() as con:
        return one(con, "SELECT * FROM policy WHERE id = 1")


def save_policy(body: dict):
    with db() as con:
        current = one(con, "SELECT * FROM policy WHERE id=1")
        rule = body.get("dup_confirm_rule")
        if rule is None:
            rule = (current or {}).get("dup_confirm_rule") or "幂等"
        if rule not in DUP_RULES:
            raise ValueError("同号双确认规则只能是 幂等 或 失败")
        con.execute(
            """UPDATE policy SET exclusive_mode=?, jam_fate=?, cancel_releases=?,
               requeue_front=?, dup_confirm_rule=? WHERE id=1""",
            (
                body.get("exclusive_mode", "独占开打"),
                body.get("jam_fate", "卡纸挂起"),
                1 if body.get("cancel_releases", True) else 0,
                1 if body.get("requeue_front", False) else 0,
                rule,
            ),
        )
        log(con, "策略", f"假脱机策略已保存 · 同号双确认={rule}")
        return one(con, "SELECT * FROM policy WHERE id = 1")


def enqueue(title: str, head_id: str, pages: int):
    with db() as con:
        head = one(con, "SELECT * FROM heads WHERE id=?", (head_id,))
        if not head:
            raise ValueError("机头不存在")
        mx = one(con, "SELECT COALESCE(MAX(queue_pos),0) AS m FROM jobs WHERE status IN ('排队','挂起')")
        pos = int(mx["m"]) + 1
        cur = con.execute(
            "INSERT INTO jobs(title, head_id, pages, status, queue_pos, confirm_round) VALUES (?,?,?,?,?,1)",
            (title, head_id, max(1, pages), "排队", pos),
        )
        jid = cur.lastrowid
        log(con, "入队", f"作业#{jid}《{title}》进假脱机，位次 {pos}")
        return one(con, "SELECT * FROM jobs WHERE id=?", (jid,))


def start_print(job_id: int):
    """同号双确认入口。

    BEGIN IMMEDIATE 把同一作业的并发确认压成串行，只可能出现两态：
      · 幂等档：第二击回放原成功回执（duplicate=1, result=idempotent），占用计数仍为一；
      · 失败档：第二击落失败回执（duplicate=1, result=failed）并抛错，不得并行第二占用。
    不同作业抢同一机头不在本回执口，由机头独占闩拦截。
    """
    cm = db()
    con = cm.__enter__()
    try:
        con.execute("BEGIN IMMEDIATE")
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise ValueError("作业不存在")
        policy = one(con, "SELECT * FROM policy WHERE id=1")
        rule = (policy or {}).get("dup_confirm_rule") or "幂等"
        key = _idem_key(job_id, job["confirm_round"])

        prior = one(
            con,
            "SELECT * FROM receipts WHERE idem_key=? AND result IN ('success','idempotent') "
            "ORDER BY id LIMIT 1",
            (key,),
        )
        if prior:
            if rule == "失败":
                con.execute(
                    "INSERT INTO receipts(idem_key, job_id, head_id, result, duplicate, detail) "
                    "VALUES (?,?,?,?,1,?)",
                    (key, job_id, job["head_id"], "failed", "同号第二次确认：失败档拒绝，未新增占用"),
                )
                log(con, "确认失败", f"作业#{job_id} 同号重复确认被失败档拒绝，占用仍只属第一次")
                con.commit()
                raise ValueError("同号重复确认：失败档要求第二次确认失败，机头仍只被第一次确认占用")
            con.execute(
                "INSERT INTO receipts(idem_key, job_id, head_id, result, duplicate, detail) "
                "VALUES (?,?,?,?,1,?)",
                (key, job_id, job["head_id"], "idempotent", "同号第二次确认：幂等回放，占用计数仍为一"),
            )
            log(con, "确认幂等", f"作业#{job_id} 同号重复确认幂等回放，未新增占用")
            con.commit()
            return {
                "作业": one(con, "SELECT * FROM jobs WHERE id=?", (job_id,)),
                "回执": one(con, "SELECT * FROM receipts WHERE idem_key=? ORDER BY id DESC LIMIT 1", (key,)),
                "幂等": True,
            }

        if job["status"] not in ("排队", "挂起"):
            raise ValueError(f"作业状态为{job['status']}，不能开打")
        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
        if paper and paper["jammed"]:
            raise ValueError("纸道卡纸，禁止开打")
        lock = one(con, "SELECT * FROM locks WHERE head_id=?", (job["head_id"],))
        if lock and lock["held"] and lock["job_id"] not in (None, job_id):
            raise ValueError("机头已被其它作业独占")
        con.execute(
            "UPDATE locks SET job_id=?, held=1, since=datetime('now') WHERE head_id=?",
            (job_id, job["head_id"]),
        )
        con.execute("UPDATE heads SET state=? WHERE id=?", ("开打中", job["head_id"]))
        con.execute(
            "UPDATE jobs SET status=?, queue_pos=0, note=? WHERE id=?",
            ("开打中", "机头独占已落闩", job_id),
        )
        con.execute(
            "UPDATE paper_path SET sheet_in_path=1, note=? WHERE id=1",
            ("纸道有张在途",),
        )
        con.execute(
            "INSERT INTO receipts(idem_key, job_id, head_id, result, duplicate, detail) "
            "VALUES (?,?,?,'success',0,?)",
            (key, job_id, job["head_id"], "首次确认成功，落独占闩"),
        )
        log(con, "开打", f"作业#{job_id} 独占机头 {job['head_id']}")
        con.commit()
        return {
            "作业": one(con, "SELECT * FROM jobs WHERE id=?", (job_id,)),
            "回执": one(con, "SELECT * FROM receipts WHERE idem_key=? ORDER BY id DESC LIMIT 1", (key,)),
            "幂等": False,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        cm.__exit__(None, None, None)


def finish_print(job_id: int):
    with db() as con:
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise ValueError("作业不存在")
        if job["status"] != "开打中":
            raise ValueError("仅开打中作业可收口")
        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
        if paper and paper["jammed"]:
            raise ValueError("卡纸未清，不能收口成功")
        con.execute(
            "UPDATE jobs SET status=?, note=? WHERE id=?",
            ("已完成", "假脱机收口", job_id),
        )
        con.execute(
            "UPDATE heads SET state=?, pages_done=pages_done+? WHERE id=?",
            ("空闲", job["pages"], job["head_id"]),
        )
        con.execute(
            "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=?",
            (job["head_id"],),
        )
        con.execute(
            "UPDATE paper_path SET sheet_in_path=0, note=? WHERE id=1",
            ("纸道清空",),
        )
        log(con, "收口", f"作业#{job_id} 完成，释放独占")
        return one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))


def set_jam(jammed: bool, note: str = ""):
    with db() as con:
        policy = one(con, "SELECT * FROM policy WHERE id=1")
        con.execute(
            "UPDATE paper_path SET jammed=?, note=? WHERE id=1",
            (1 if jammed else 0, note or ("卡纸检出" if jammed else "卡纸已清")),
        )
        if jammed:
            active = rows(con, "SELECT * FROM jobs WHERE status='开打中'")
            fate = (policy or {}).get("jam_fate") or "卡纸挂起"
            for j in active:
                if fate == "卡纸作废":
                    con.execute(
                        "UPDATE jobs SET status=?, note=? WHERE id=?",
                        ("已作废", "卡纸作废", j["id"]),
                    )
                    con.execute(
                        "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=?",
                        (j["head_id"],),
                    )
                    con.execute("UPDATE heads SET state=? WHERE id=?", ("空闲", j["head_id"]))
                else:
                    con.execute(
                        "UPDATE jobs SET status=?, note=? WHERE id=?",
                        ("挂起", "卡纸挂起待清", j["id"]),
                    )
                    con.execute("UPDATE heads SET state=? WHERE id=?", ("卡纸", j["head_id"]))
            log(con, "卡纸", f"纸道卡纸 · 命运={fate}")
        else:
            for h in rows(con, "SELECT * FROM heads WHERE state='卡纸'"):
                lock = one(con, "SELECT * FROM locks WHERE head_id=?", (h["id"],))
                if lock and lock["held"]:
                    con.execute("UPDATE heads SET state=? WHERE id=?", ("开打中", h["id"]))
                else:
                    con.execute("UPDATE heads SET state=? WHERE id=?", ("空闲", h["id"]))
            log(con, "清卡", "纸道卡纸已清除")
        return one(con, "SELECT * FROM paper_path WHERE id=1")


def cancel_job(job_id: int):
    with db() as con:
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise ValueError("作业不存在")
        if job["status"] in ("已完成", "已取消", "已作废"):
            raise ValueError("终态作业不能取消")
        policy = one(con, "SELECT * FROM policy WHERE id=1")
        release = bool((policy or {}).get("cancel_releases", 1))
        con.execute(
            "UPDATE jobs SET status=?, note=? WHERE id=?",
            ("已取消", "操作员取消", job_id),
        )
        if release or job["status"] == "开打中":
            con.execute(
                "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=? AND (job_id=? OR held=1)",
                (job["head_id"], job_id),
            )
            con.execute("UPDATE heads SET state=? WHERE id=?", ("空闲", job["head_id"]))
            con.execute(
                "UPDATE paper_path SET sheet_in_path=0, note=? WHERE id=1",
                ("取消后纸道清空",),
            )
        log(con, "取消", f"作业#{job_id} 已取消 · 释放独占={1 if release else 0}")
        return one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))


def requeue_job(job_id: int):
    with db() as con:
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise ValueError("作业不存在")
        if job["status"] not in ("挂起", "已取消", "已作废"):
            raise ValueError("仅挂起/取消/作废可重排队")
        policy = one(con, "SELECT * FROM policy WHERE id=1")
        front = bool((policy or {}).get("requeue_front", 0))
        if front:
            con.execute("UPDATE jobs SET queue_pos = queue_pos + 1 WHERE status='排队'")
            pos = 1
        else:
            mx = one(con, "SELECT COALESCE(MAX(queue_pos),0) AS m FROM jobs WHERE status='排队'")
            pos = int(mx["m"]) + 1
        con.execute(
            "UPDATE jobs SET status=?, queue_pos=?, note=?, confirm_round=confirm_round+1 WHERE id=?",
            ("排队", pos, "重排队入列", job_id),
        )
        lock = one(con, "SELECT * FROM locks WHERE head_id=? AND job_id=?", (job["head_id"], job_id))
        if lock and lock["held"]:
            con.execute(
                "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=?",
                (job["head_id"],),
            )
            con.execute("UPDATE heads SET state=? WHERE id=?", ("空闲", job["head_id"]))
        log(
            con,
            "重排",
            f"作业#{job_id} 重回假脱机 · 位次={pos} · 插队={1 if front else 0} · 确认轮次+1，旧回执留档",
        )
        return one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))


def verify_seam():
    with db() as con:
        jobs = rows(con, "SELECT * FROM jobs ORDER BY id")
        locks = list_locks() if False else rows(
            con,
            """SELECT l.head_id, l.job_id, l.held, h.state AS head_state
               FROM locks l JOIN heads h ON h.id = l.head_id""",
        )
        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
        issues = []
        for lk in locks:
            if lk["held"] and lk["job_id"]:
                j = one(con, "SELECT * FROM jobs WHERE id=?", (lk["job_id"],))
                if not j:
                    issues.append(f"独占闩挂着不存在的作业#{lk['job_id']}")
                else:
                    if j["status"] not in ("开打中", "挂起"):
                        issues.append(f"机头 {lk['head_id']} 仍占作业#{lk['job_id']}，但作业已是{j['status']}")
                    key = _idem_key(lk["job_id"], j["confirm_round"])
                    has_success = one(
                        con,
                        "SELECT id FROM receipts WHERE idem_key=? AND result='success' LIMIT 1",
                        (key,),
                    )
                    if not has_success:
                        issues.append(f"机头 {lk['head_id']} 占着作业#{lk['job_id']}，却无本轮成功回执，回执与占用对不上")
                if lk["head_state"] == "空闲":
                    issues.append(f"机头 {lk['head_id']} 闩仍占，态却是空闲")
            if not lk["held"] and lk["head_state"] == "开打中":
                issues.append(f"机头 {lk['head_id']} 无闩却显示开打中")
        printing = [j for j in jobs if j["status"] == "开打中"]
        if printing and paper and not paper["sheet_in_path"] and not paper["jammed"]:
            issues.append("有开打中作业，纸道却无在途张")
        return {
            "一致": len(issues) == 0,
            "问题": issues,
            "作业数": len(jobs),
            "开打中": len(printing),
            "纸道卡纸": bool(paper and paper["jammed"]),
        }


def list_events(limit: int = 80):
    with db() as con:
        return rows(con, "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))


def list_receipts(job_id: int | None = None):
    with db() as con:
        if job_id is None:
            return rows(con, "SELECT * FROM receipts ORDER BY id DESC LIMIT 100")
        return rows(
            con,
            "SELECT * FROM receipts WHERE job_id=? ORDER BY id DESC",
            (job_id,),
        )
