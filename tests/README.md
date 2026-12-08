# 同号双确认验收袋

确认席（开打手）对**同一作业号连点两次确认**只有两档，互不相串：

- **幂等档（dup_start_idem/idem_one_lock.py）**：第二击幂等回放原回执（`result=idempotent, duplicate=1`），占用计数仍为一，最终只有一笔占用。
- **失败档（dup_start_fail/second_confirm_fails.py）**：第二击必须失败（HTTP 400）并留失败回执（`result=failed, duplicate=1`），不得并行第二占用，占用仍只属第一次。

改口后再点必须对调（两袋各含一条对调用例），永远只幂等则不能结案。

## 接线清单

| 文件 | 验收点 |
| --- | --- |
| `dup_start_idem/idem_one_lock.py` | 幂等袋：双击一闩、回执可核、改口对调、他页保档 |
| `dup_start_fail/second_confirm_fails.py` | 失败袋：第二击失败留痕、第三击仍失败、改口对调 |
| `single_click_ok.py` | 单次对照：一击一闩一张成功回执（两档各一） |
| `peer_occupancy_safe.py` | 邻机：乙占用禁被甲连点带走；他作业抢同机头由独占闩拦截、不进回执口 |
| `fixtures/kill_session_mid_double_hit.py` | 双击途中杀 DB 会话（未提交即回滚），不得留双占用/残闩 |
| `fixtures/parallel_two_confirms.py` | 真 uvicorn 两笔提交并发，不得出现第三态双开 |

每个文件都可独立直跑（`python -I <file>`，临时库自动清理），也可统一跑：

```bash
pip install -r requirements-dev.txt
python -m pytest
```
