# 「联系我」维护

## 创建、查找和补发

创建前必须取得用户对本次环境的明确选择。环境不清楚时先问，已说明时直接沿用。按指定环境唯一解析接待部门或员工。用户说“scene 值 abc”时，把 `abc` 原样用作渠道 `state`。未提供渠道时留空。

新建时，用户未明确指定好友验证方式就省略 `verification`，由脚本默认免验证。用户本次明确要求“需要验证”时传 `verification: "required"`，明确要求“免验证”时传 `verification: "skip"`。用户明确要求复制某个旧码的设置时，可沿用该码的验证方式。收到 `invalid_verification` 后按本次请求修正参数并重试。

| 操作 | 输入 |
| --- | --- |
| `contact-way.create` | `environment`（test/prod）、`requestId`（本次原始微信请求的稳定消息编号，重试沿用）、`departments`（整数部门 ID 列表）或 `users`（员工 ID 列表），可选 `state`、`verification`（默认 `skip`） |
| `contact-way.find` | `environment`，可按 `state`、`since`、`through`（北京时间日期）、`audience`（创建时的部门或员工名）过滤本群台账 |
| `contact-way.resend` | `environment`、本群台账中的 `configId` |

生产走插件运营工具。创建时展示项目、环境、接待范围、渠道和验证方式，由预览人在群里确认。测试环境在用户已明确要求创建时，直接运行 `python3 scripts/contact_delivery.py --env test --chat-id <当前群ID> create --inputs '<JSON>'`。查找和补发使用同一脚本的 `find` 和 `resend`。生产不得从测试脚本调用。

创建成功后脚本先持久登记 config_id，再读回配置并打包。ZIP 包含原图和《二维码信息.txt》。生产环境由微信插件投递；测试脚本返回 `attachmentPath` 后，在当前群用 `message` 工具的 send 操作把该路径作为文件附件发送。以发送回执为准。找到多个同渠道码时，按日期和接待范围让用户指定。创建或投递结果不明时先查询，补发使用原 config_id。

## 生产环境

明确要求生产时使用 `wechat_wecom_operations`，按下表传入 `operation` 和 `inputs`。

| operation | inputs | 用途 |
| --- | --- | --- |
| `contact-way.list` | `since`、`through`（YYYY-MM-DD） | 按创建日期查清单 |
| `contact-way.get` | `configId` | 查详情 |
| `contact-way.replace` | `configId`、`users`（完整员工 ID 列表） | 预览换人 |

换人时先解析员工身份，再向用户展示目标码、渠道、原名单、新名单及完整确认指令。发起人在当前群发送「确认变更 确认码」后，插件调用同一业务操作执行并核对结果。

## 测试环境

在技能根目录执行 `python3 scripts/contact_way.py --chat-id <当前群ID>`，后接以下操作。调用由已安装的 `wecom-api` 脚本完成。

- `list --since YYYY-MM-DD --through YYYY-MM-DD`：按北京时间的创建日期（含首尾日）分页查应用可见配置，列出二维码、渠道和接待范围。部门配置单独展示；部分详情失败时报告缺口。
- `get CONFIG_ID`：读取一个配置。按实际类型说明是二维码还是小程序入口。
- `replace CONFIG_ID --user USERID1 --user USERID2`：只读预览。先核对员工身份，展示环境、目标码、state、验证方式、现有名单和变更后的**完整名单**。明确指出哪些人会退出接待、哪些人会加入。预览期间原码照常按原名单分配。
- 用户核对预览并同意后，以同一参数加 `--apply PREVIEW_TOKEN` 执行。确认仅适用于本次码和名单；目标、名单或配置有变时重新预览。名单相同时报告无需变更。只支持无部门分配的普通二维码，保留单人或多人类型。
- 写后以企微详情读回核对接待名单、state、验证方式及二维码地址。结果不明时先查询；避免重复提交。已投放物料的实际可扫性需用旧码验证。

参考 [企业微信「联系我」管理](https://developer.work.weixin.qq.com/document/path/92572)。
