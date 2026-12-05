# DEER 违规建群核查：导出客户群原始数据

用户要求查违规建群、导出建群 raw data、群主或客户群外部成员明细时使用本场景。导出范围是所选应用可见的客户群。仅在有明确违规判定规则和充分数据时标记违规。

### 生产导出

用户明确要求生产环境时，调用 `wechat_wecom_operations`。微信渠道管理员和由其在本群任命的企微运营员都可以导出。以 `customer-groups.export` 开始任务，`inputs` 可为空，或提供 `owners`（群主 userid 列表）。需要 FA 匹配时传 `matchFA: true`，后台读取该群和环境预置的员工主数据。管理员可将同环境员工 CSV 放在 OpenClaw 数据目录的 `data/wecom-operations/group-exports/<作用域>/employees.csv`；作用域取导出目录中任务号的父目录名。

保留返回的 `jobId`，用 `customer-groups.status` 和该编号在原群查询至结束，每次查询均核验权限。完成后通过文件工具将两份 CSV 发回原群。遇到 `partial`，同时说明受影响阶段和异常数量；失败或中断时不要交付半成品。

### 测试导出

从 Skill 根目录执行：

```bash
python3 scripts/export_groups.py --chat-id '<当前群ID>' --env test --output '<新输出目录>'
```

可重复传入 `--owner USERID` 缩小范围，不传则列出当前应用可见客户群。有同环境的 DEER 员工主数据时，可加 `--employees-csv <文件>`，按 `wecom_userid` 匹配 `role=FA` 和员工姓名。脚本通过已安装的 `wecom.py` 读取客户群列表及详情，再对去重后的外部成员 ID 调用客户详情。两种查询在同一已绑定会话和环境中执行。
检查退出状态和 `summary.json`。退出码 2 表示存在异常或结果不完整，交付时注明影响。

### 数据口径

当前群主是采集时的群主。群成员 `type=1` 为本企业内部，`type=2` 为外部联系人。未知分类时两类人数留空。

用 `chat_id` 关联两份 CSV：

- `groups.csv` 保留一群一行的现有字段。建群时间和采集时间均使用带 +08:00 的 ISO 8601 格式。
- `group_external_members.csv` 一群一位外部成员一行，含 `external_user_id`、微信昵称、可见跟进员工 ID、查找状态、FA ID 和 FA 姓名。客户详情查不到时保留群成员记录，使用群详情已返回的成员姓名（如有）。`lookup_status` 为 `ok`、`partial` 或 `unavailable`。跟进员工限于当前应用可见的关系。需要核查历史添加关系时，后续可由同环境的 DEER 数据按 `external_user_id` 补充。
