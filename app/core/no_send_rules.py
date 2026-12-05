"""ops（运营辅助）包「不得外发」规则表。

规则依据：本工单范围 —— 静态检查用 AST 扫描 ops 包，禁止 import 邮件、短信、
即时通讯、公众号/社交平台 SDK；除网关客户端与复核队列客户端外，禁止直接使用
httpx / requests。

新增依赖时只改这张表：检查脚本 `tools/check_ops_no_send.py`、CI 与测试都读同一份
规则，避免「脚本里禁了、测试里没禁」的漂移。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ForbiddenDependency:
    """一条禁止依赖。module 按点分段前缀匹配。"""

    module: str
    category: str      # email / sms / im / social / transport
    label: str         # 面向人读的渠道名
    reason: str        # 为什么在 ops 包内被禁


# 邮件：SMTP 与常见营销/事务邮件 SDK
# 短信：云厂商短信 SDK 与聚合短信 SDK
# 即时通讯：推送/企业 IM/机器人 SDK
# 社交与公众号：公众号、小程序客服、社交平台 SDK
FORBIDDEN_DEPENDENCIES: tuple[ForbiddenDependency, ...] = (
    ForbiddenDependency(
        "smtplib", "email", "SMTP 发信",
        "ops 不得直接投递邮件；生成内容只能进复核队列，由人工在邮件渠道自行发布",
    ),
    ForbiddenDependency(
        "aiosmtplib", "email", "SMTP 发信（异步）",
        "异步 SMTP 客户端同样能直连收件服务器，ops 包内一律禁止",
    ),
    ForbiddenDependency(
        "yagmail", "email", "Gmail 发信",
        "封装 Gmail 的第三方发信库，绕过网关即失去审计",
    ),
    ForbiddenDependency(
        "sendgrid", "email", "SendGrid 发信 API",
        "境外邮件营销 API，既有外发风险也不符合数据不出境约定",
    ),
    ForbiddenDependency(
        "mailjet", "email", "Mailjet 发信 API",
        "第三方邮件 API，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "postmarker", "email", "Postmark 发信 API",
        "第三方邮件 API，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "mailchimp3", "email", "Mailchimp 营销邮件",
        "营销邮件平台 SDK，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "twilio", "sms", "Twilio 短信",
        "境外短信/语音 API，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "alibabacloud_dysmsapi", "sms", "阿里云短信",
        "云短信 SDK 可直接触达终端用户，必须由人工在渠道内发布",
    ),
    ForbiddenDependency(
        "aliyunsdkcore", "sms", "阿里云 OpenAPI（短信）",
        "通用云 OpenAPI 客户端可调用短信接口，ops 包内禁止",
    ),
    ForbiddenDependency(
        "qcloudsms_py", "sms", "腾讯云短信",
        "云短信 SDK 可直接触达终端用户，ops 包内禁止",
    ),
    ForbiddenDependency(
        "tencentcloud", "sms", "腾讯云 SDK（短信/推送）",
        "通用云 SDK 含短信与推送接口，ops 包内禁止",
    ),
    ForbiddenDependency(
        "submail", "sms", "赛邮短信",
        "聚合短信 SDK，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "montnets", "sms", "梦网短信",
        "短信网关 SDK，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "jpush", "im", "极光推送",
        "移动推送 SDK 可直接向用户设备外发消息",
    ),
    ForbiddenDependency(
        "getui", "im", "个推推送",
        "移动推送 SDK 可直接向用户设备外发消息",
    ),
    ForbiddenDependency(
        "wechaty", "im", "微信个人号机器人",
        "个人号机器人可自动发消息，属明确禁止的外发通道",
    ),
    ForbiddenDependency(
        "dingtalk", "im", "钉钉机器人",
        "企业 IM 机器人可直接发群消息，必须由人工在渠道内发布",
    ),
    ForbiddenDependency(
        "dingtalk_sdk", "im", "钉钉 SDK",
        "企业 IM SDK 可直接发消息，ops 包内禁止",
    ),
    ForbiddenDependency(
        "lark_oapi", "im", "飞书开放接口 SDK",
        "飞书 SDK 可发消息/建群发，ops 包内禁止",
    ),
    ForbiddenDependency(
        "feishu", "im", "飞书 SDK",
        "飞书 SDK 可发消息，ops 包内禁止",
    ),
    ForbiddenDependency(
        "slack_sdk", "im", "Slack SDK",
        "境外 IM SDK，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "slack", "im", "Slack SDK",
        "境外 IM SDK，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "discord", "im", "Discord SDK",
        "境外 IM SDK，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "telegram", "im", "Telegram Bot API",
        "境外 IM Bot，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "wechatpy", "social", "微信公众号/小程序接口",
        "公众号接口可群发与客服消息外发，ops 包内禁止",
    ),
    ForbiddenDependency(
        "werobot", "social", "微信公众号框架",
        "公众号框架封装群发/客服消息，ops 包内禁止",
    ),
    ForbiddenDependency(
        "wechat", "social", "微信 SDK",
        "微信相关 SDK 一律按公众号外发处理",
    ),
    ForbiddenDependency(
        "tweepy", "social", "X/Twitter API",
        "境外社交平台 SDK，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "facebook", "social", "Facebook SDK",
        "境外社交平台 SDK，属于禁止的外发通道",
    ),
    ForbiddenDependency(
        "linebot", "social", "LINE Bot SDK",
        "境外社交平台 SDK，属于禁止的外发通道",
    ),
)


# 直接网络访问：只允许出现在网关客户端与复核队列客户端这两个文件里。
DIRECT_HTTP_MODULES: tuple[str, ...] = (
    "httpx",
    "requests",
    "aiohttp",
    "urllib3",
    "http.client",
    "urllib.request",
)

# 白名单文件名（相对 ops 包根）。键是允许的模块文件，值是它被允许的原因。
OPS_HTTP_CLIENT_ALLOWED_FILES: dict[str, str] = {
    "gateway_client.py": "唯一的模型网关出站通道，内置主机白名单传输层",
    "review_queue_client.py": "唯一的复核队列出站通道，内置主机白名单传输层",
    "transport.py": "白名单传输层自身需要 httpx 类型（不发起业务请求）",
}


def dependency_categories() -> dict[str, tuple[str, ...]]:
    """按类别汇总，供 README / 策略接口展示。"""

    grouped: dict[str, list[str]] = {}
    for dep in FORBIDDEN_DEPENDENCIES:
        grouped.setdefault(dep.category, []).append(dep.module)
    return {category: tuple(modules) for category, modules in grouped.items()}


def match_dependency(module_name: str) -> ForbiddenDependency | None:
    """按点分段前缀匹配：smtplib.x 命中 smtplib，smtplibx 不命中。"""

    parts = module_name.split(".")
    for dep in FORBIDDEN_DEPENDENCIES:
        dep_parts = dep.module.split(".")
        if parts[: len(dep_parts)] == dep_parts:
            return dep
    return None


def match_direct_http(module_name: str) -> str | None:
    parts = module_name.split(".")
    for allowed in DIRECT_HTTP_MODULES:
        allowed_parts = allowed.split(".")
        if parts[: len(allowed_parts)] == allowed_parts:
            return allowed
    return None
