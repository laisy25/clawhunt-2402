# 禁依赖规则表（代码单一事实源：`app/core/no_send_rules.py`）

共 31 个禁止模块，按渠道分 4 类。本文件由 `tools/dump_rule_table.py` 生成，CI 可用 `--check` 校验未漂移。

| # | 模块（前缀匹配） | 类别 | 渠道 | 禁止原因 |
| ---: | --- | --- | --- | --- |
| 1 | `smtplib` | email | 邮件 | ops 不得直接投递邮件；生成内容只能进复核队列，由人工在邮件渠道自行发布 |
| 2 | `aiosmtplib` | email | 邮件 | 异步 SMTP 客户端同样能直连收件服务器，ops 包内一律禁止 |
| 3 | `yagmail` | email | 邮件 | 封装 Gmail 的第三方发信库，绕过网关即失去审计 |
| 4 | `sendgrid` | email | 邮件 | 境外邮件营销 API，既有外发风险也不符合数据不出境约定 |
| 5 | `mailjet` | email | 邮件 | 第三方邮件 API，属于禁止的外发通道 |
| 6 | `postmarker` | email | 邮件 | 第三方邮件 API，属于禁止的外发通道 |
| 7 | `mailchimp3` | email | 邮件 | 营销邮件平台 SDK，属于禁止的外发通道 |
| 8 | `twilio` | sms | 短信 | 境外短信/语音 API，属于禁止的外发通道 |
| 9 | `alibabacloud_dysmsapi` | sms | 短信 | 云短信 SDK 可直接触达终端用户，必须由人工在渠道内发布 |
| 10 | `aliyunsdkcore` | sms | 短信 | 通用云 OpenAPI 客户端可调用短信接口，ops 包内禁止 |
| 11 | `qcloudsms_py` | sms | 短信 | 云短信 SDK 可直接触达终端用户，ops 包内禁止 |
| 12 | `tencentcloud` | sms | 短信 | 通用云 SDK 含短信与推送接口，ops 包内禁止 |
| 13 | `submail` | sms | 短信 | 聚合短信 SDK，属于禁止的外发通道 |
| 14 | `montnets` | sms | 短信 | 短信网关 SDK，属于禁止的外发通道 |
| 15 | `jpush` | im | 即时通讯/推送 | 移动推送 SDK 可直接向用户设备外发消息 |
| 16 | `getui` | im | 即时通讯/推送 | 移动推送 SDK 可直接向用户设备外发消息 |
| 17 | `wechaty` | im | 即时通讯/推送 | 个人号机器人可自动发消息，属明确禁止的外发通道 |
| 18 | `dingtalk` | im | 即时通讯/推送 | 企业 IM 机器人可直接发群消息，必须由人工在渠道内发布 |
| 19 | `dingtalk_sdk` | im | 即时通讯/推送 | 企业 IM SDK 可直接发消息，ops 包内禁止 |
| 20 | `lark_oapi` | im | 即时通讯/推送 | 飞书 SDK 可发消息/建群发，ops 包内禁止 |
| 21 | `feishu` | im | 即时通讯/推送 | 飞书 SDK 可发消息，ops 包内禁止 |
| 22 | `slack_sdk` | im | 即时通讯/推送 | 境外 IM SDK，属于禁止的外发通道 |
| 23 | `slack` | im | 即时通讯/推送 | 境外 IM SDK，属于禁止的外发通道 |
| 24 | `discord` | im | 即时通讯/推送 | 境外 IM SDK，属于禁止的外发通道 |
| 25 | `telegram` | im | 即时通讯/推送 | 境外 IM Bot，属于禁止的外发通道 |
| 26 | `wechatpy` | social | 公众号/社交平台 | 公众号接口可群发与客服消息外发，ops 包内禁止 |
| 27 | `werobot` | social | 公众号/社交平台 | 公众号框架封装群发/客服消息，ops 包内禁止 |
| 28 | `wechat` | social | 公众号/社交平台 | 微信相关 SDK 一律按公众号外发处理 |
| 29 | `tweepy` | social | 公众号/社交平台 | 境外社交平台 SDK，属于禁止的外发通道 |
| 30 | `facebook` | social | 公众号/社交平台 | 境外社交平台 SDK，属于禁止的外发通道 |
| 31 | `linebot` | social | 公众号/社交平台 | 境外社交平台 SDK，属于禁止的外发通道 |

## 直连 HTTP 模块（只在两个客户端文件内允许）

| 模块 | 说明 |
| --- | --- |
| `httpx` | 必须经白名单传输层，不得在业务模块直接使用 |
| `requests` | 必须经白名单传输层，不得在业务模块直接使用 |
| `aiohttp` | 必须经白名单传输层，不得在业务模块直接使用 |
| `urllib3` | 必须经白名单传输层，不得在业务模块直接使用 |
| `http.client` | 必须经白名单传输层，不得在业务模块直接使用 |
| `urllib.request` | 必须经白名单传输层，不得在业务模块直接使用 |

## 允许使用 httpx/requests 的文件

| 文件 | 允许原因 |
| --- | --- |
| `gateway_client.py` | 唯一的模型网关出站通道，内置主机白名单传输层 |
| `review_queue_client.py` | 唯一的复核队列出站通道，内置主机白名单传输层 |
