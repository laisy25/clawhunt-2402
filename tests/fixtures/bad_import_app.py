"""故意违规的 ops 模块夹具：证明 import smtplib 后静态检查会失败。

放在 tests/fixtures 而不是 app/ops，避免真的把违规代码交付出去；
测试把本目录当成 --root 传给检查脚本，等价于「测试分支里加了一行 import」。
"""

import smtplib  # noqa: F401  故意违规：邮件外发

import requests  # noqa: F401  故意违规：非网关/复核队列客户端直接使用 HTTP


def notify_by_email(host: str, user: str, password: str) -> None:
    with smtplib.SMTP(host, 25, timeout=3) as smtp:
        smtp.login(user, password)
