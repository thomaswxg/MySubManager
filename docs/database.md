# MySub Manager 数据库设计说明

## 核心数据表
1. `users`：用户账号、bcrypt 密码哈希、角色（`admin` / `user` / `readonly`）、启用状态及 `token_version`。
2. `revoked_tokens`：已退出登录的 JWT `jti` 吊销列表。
3. `subscriptions`：订阅名称、Fernet 加密订阅地址（`url_encrypted`）、脱敏展示地址（`url_masked`）、状态（`pending` / `updating` / `success` / `failed` / `expired`）、更新间隔、下次更新时间、重试次数。
4. `nodes`：统一节点信息（名称、服务器、端口、协议、地区、启用状态、最近延迟、状态、SHA-256 指纹、Fernet 加密凭据 `credentials_encrypted`、非敏感传输参数 `params_json`）。
5. `node_groups`：用户自定义节点分组。
6. `node_group_items`：节点与分组的多对多关联表（`uq_group_node` 唯一约束）。
7. `node_tests`：节点测速历史记录（TCP / proxy、目标地址、延迟、状态、错误信息）。
8. `subscription_usage`：服务商流量与到期信息历史（`upload_bytes`、`download_bytes`、`total_bytes`、`remaining_bytes`、`expire_at`）。
9. `update_tasks`：订阅手动/定时/重试更新任务记录。
10. `operation_logs`：脱敏后的用户操作与管理员审计日志。
11. `xray_inbounds`：Xray/3X-UI 风格入站期望配置，包括协议、监听地址、传输层、TLS/REALITY 参数和启用状态。
12. `xray_clients`：入站下的单客户端身份，包括 Fernet 加密凭据、流量配额与用量、到期时间、IP 限制、最近在线信息，以及可独立吊销的订阅 token。

`xray_inbounds` 与 `xray_clients` 是新增表，应用启动时通过 `create_all` 自动创建，不需要修改已有业务表。
