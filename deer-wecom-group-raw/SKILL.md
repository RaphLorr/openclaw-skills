---
name: deer-wecom-group-raw
description: 导出 DEER 客户群汇总和外部成员明细两份 CSV。通过企业微信的 external_user_id 查询客户昵称和应用可见的跟进员工，可用员工主数据识别 FA。
---

# 导出 DEER 客户群原始数据

1. 读取已安装的 wecom-api 技能，验证会话属于正式绑定的 DEER 项目并按其规则选择环境。生产仅在本次明确指定且请求者具备管理员权限时使用。
2. 在有授权的运行环境执行（占位符换成当前会话和已批准环境）：

```bash
python3 scripts/export_groups.py --chat-id '<当前会话ID>' --env '<环境>' --output '<新输出目录>'
```

可重复传入 `--owner USERID` 缩小范围，不传则列出当前应用可见客户群。有同环境的 DEER 员工主数据时，可加 `--employees-csv <文件>`，按 `wecom_userid` 匹配 `role=FA` 和员工姓名。脚本通过已安装的 `wecom.py` 读取客户群列表及详情，再对去重后的外部成员 ID 调用客户详情。两种查询在同一已绑定会话和环境中执行。
3. 检查退出状态和 `summary.json`。退出码 2 表示存在异常或结果不完整，交付时注明影响。只在已授权范围内交付 CSV。当前群主是采集时的群主。群成员 `type=1` 为本企业内部，`type=2` 为外部联系人。未知分类时两类人数留空。

用 `chat_id` 关联两份 CSV：

- `groups.csv` 保留一群一行的现有字段。建群时间和采集时间均使用带 +08:00 的 ISO 8601 格式。
- `group_external_members.csv` 一群一位外部成员一行，含 `external_user_id`、微信昵称、可见跟进员工 ID、查找状态、FA ID 和 FA 姓名。客户详情查不到时保留群成员记录，使用群详情已返回的成员姓名（如有）。`lookup_status` 为 `ok`、`partial` 或 `unavailable`。跟进员工限于当前应用可见的关系。需要核查历史添加关系时，后续可由同环境的 DEER 数据按 `external_user_id` 补充。
