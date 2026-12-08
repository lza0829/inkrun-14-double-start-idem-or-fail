import { useCallback, useEffect, useState } from "react";
import { api } from "../api";

const RULES = ["幂等", "失败"];

export default function StartPrint() {
  const [jobs, setJobs] = useState([]);
  const [policy, setPolicy] = useState(null);
  const [receipts, setReceipts] = useState([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const refresh = useCallback(async () => {
    const [j, p, r] = await Promise.all([api.jobs(), api.policy(), api.receipts()]);
    setJobs(j);
    setPolicy(p);
    setReceipts(r);
  }, []);

  useEffect(() => {
    refresh().catch((e) => setErr(e.message));
  }, [refresh]);

  async function saveRule(rule) {
    setErr("");
    setMsg("");
    try {
      const saved = await api.savePolicy({ ...policy, dup_confirm_rule: rule });
      setPolicy(saved);
      setMsg(`同号回执规则已切到「${rule}」`);
    } catch (ex) {
      setErr(ex.message);
    }
  }

  async function start(id) {
    // 确认席连点防护：在途确认未回前按钮禁用，双击也只能排队进后端的幂等/失败口
    if (busy) return;
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const r = await api.start(id);
      if (r["幂等"]) {
        setMsg(`作业#${id} 同号第二击幂等回放，未新增占用（回执 ${r["回执"].result}）`);
      } else {
        setMsg(`作业#${id} 已开打并落独占闩（回执 ${r["回执"].result}）`);
      }
      await refresh();
    } catch (ex) {
      setErr(ex.message);
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  async function finish(id) {
    setErr("");
    setMsg("");
    try {
      await api.finish(id);
      setMsg(`作业#${id} 已收口，释放机头`);
      await refresh();
    } catch (ex) {
      setErr(ex.message);
    }
  }

  const ready = jobs.filter((j) => j.status === "排队" || j.status === "挂起");
  const active = jobs.filter((j) => j.status === "开打中");

  return (
    <>
      <h2>开打手 · 确认席</h2>
      <p className="lead">
        当前独占模式：{policy ? policy.exclusive_mode : "…"}。开打会占住机头，收口才释放。
      </p>

      <div className="panel">
        <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>同号回执规则（连点两次确认怎么认）</h3>
        <p className="lead">
          同一作业号的第二次确认只能走一档，两档不串：
          「幂等」回放原回执、占用计数仍为一；「失败」第二击必须失败并留失败回执、不得并行第二占用。
        </p>
        <div style={{ display: "flex", gap: "0.6rem", alignItems: "center" }}>
          {RULES.map((rule) => (
            <button
              key={rule}
              type="button"
              className={policy && policy.dup_confirm_rule === rule ? "" : "ghost"}
              onClick={() => saveRule(rule)}
              disabled={!policy || busy}
            >
              {policy && policy.dup_confirm_rule === rule ? "● " : "○ "}
              {rule === "幂等" ? "幂等档（第二击回放）" : "失败档（第二击失败留痕）"}
            </button>
          ))}
        </div>
      </div>

      <div className="panel">
        <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>可开打</h3>
        <table>
          <thead>
            <tr>
              <th>编号</th>
              <th>标题</th>
              <th>机头</th>
              <th>状态</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {ready.map((j) => (
              <tr key={j.id}>
                <td>{j.id}</td>
                <td>{j.title}</td>
                <td>{j.head_id}</td>
                <td>{j.status}</td>
                <td>
                  <button type="button" disabled={busy} onClick={() => start(j.id)}>
                    确认开打
                  </button>
                </td>
              </tr>
            ))}
            {!ready.length && (
              <tr>
                <td colSpan={5}>没有排队或挂起作业</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>开打中</h3>
        <table>
          <thead>
            <tr>
              <th>编号</th>
              <th>标题</th>
              <th>机头</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {active.map((j) => (
              <tr key={j.id}>
                <td>{j.id}</td>
                <td>{j.title}</td>
                <td>{j.head_id}</td>
                <td>
                  <button type="button" className="ghost" onClick={() => finish(j.id)}>
                    收口
                  </button>
                </td>
              </tr>
            ))}
            {!active.length && (
              <tr>
                <td colSpan={4}>当前没有开打中作业</td>
              </tr>
            )}
          </tbody>
        </table>
        {msg && <p className="okmsg">{msg}</p>}
        {err && <p className="msg">{err}</p>}
      </div>

      <div className="panel">
        <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>同号回执（每击留痕，可核）</h3>
        <table>
          <thead>
            <tr>
              <th>回执号</th>
              <th>作业</th>
              <th>机头</th>
              <th>结果</th>
              <th>重复击</th>
              <th>幂等键</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            {receipts.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>#{r.job_id}</td>
                <td>{r.head_id}</td>
                <td>
                  <span
                    className={
                      r.result === "success"
                        ? "tag ok"
                        : r.result === "failed"
                          ? "tag bad"
                          : "tag warn"
                    }
                  >
                    {r.result}
                  </span>
                </td>
                <td>{r.duplicate ? "是" : "—"}</td>
                <td>{r.idem_key}</td>
                <td>{r.detail}</td>
              </tr>
            ))}
            {!receipts.length && (
              <tr>
                <td colSpan={7}>暂无回执</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
