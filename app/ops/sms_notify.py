"""演示用：测试分支里插入一行 import smtplib，预期 CI 静态检查失败。

这个文件只存在于 demo/ci-fail-smtplib 分支，不会合入 main；
用途是给验收①提供一次真实的流水线失败记录。
"""

import smtplib  # 故意违规：ops 包内直接引入 SMTP 发信


def mail(host: str, user: str, password: str) -> None:
    with smtplib.SMTP(host, 25, timeout=3) as smtp:
        smtp.login(user, password)
