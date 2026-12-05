# GitHub Actions 运行记录（真实流水线）

仓库：https://github.com/laisy25/clawhunt-2402 （public）
工作流：`.github/workflows/ops-no-send.yml` 四步串行：静态检查 → 路由检查 →
`python -m pytest` → 规则表文档漂移校验。

| 运行 | 分支 | 结论 | 链接 | 说明 |
| --- | --- | --- | --- | --- |
| 47538243187 | `main` | success（12s） | https://github.com/laisy25/clawhunt-2402/actions/runs/47538243187 | 当前代码：静态检查 0 违规、路由检查 5 条全干净、`83 passed`、规则表文档未漂移 |
| 47537599998 | `main` | success（24s） | https://github.com/laisy25/clawhunt-2402/actions/runs/47537599998 | 白名单加固后的通过记录（`78 passed`） |
| 47536995748 | `main` | success（19s） | https://github.com/laisy25/clawhunt-2402/actions/runs/47536995748 | 首版通过记录（`75 passed`） |
| 47536796967 | `demo/ci-fail-smtplib` | failure（10s） | https://github.com/laisy25/clawhunt-2402/actions/runs/47536796967 | 分支只加了一行 `import smtplib`，静态检查在第一步失败 |

## 失败运行的日志摘录（验收①）

完整原始日志见 `evidence/ci-failure-log.txt`。

```
ops 发信守卫 · 静态检查
  扫描目录: /home/runner/work/clawhunt-2402/clawhunt-2402/app/ops
  文件数: 6
  禁止依赖: 31 个（邮件/短信/IM/公众号·社交）

FAIL sms_notify.py:7:7  import smtplib  [email]  SMTP 发信：ops 不得直接投递邮件；生成内容只能进复核队列，由人工在邮件渠道自行发布

违规 1 处 · CI 失败（exit 1）
##[error]Process completed with exit code 1.
```

`demo/ci-fail-smtplib` 分支保留在远端作为凭证，不合入 `main`；`main` 上后续提交
（README/evidence 补链接）同样触发本工作流，运行记录可在仓库 Actions 页查看。

## 复跑方式

```bash
python tools/check_ops_no_send.py      # exit 0
python tools/check_ops_routes.py       # exit 0
python -m pytest                       # 83 passed
python tools/dump_rule_table.py --check
```
