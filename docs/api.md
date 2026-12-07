# MySub Manager API 说明

所有业务接口均挂载于 `/api/v1` 前缀，启动服务后可访问 `/docs` 查看完整交互式 Swagger 文档。

## 接口分组
- **认证与用户**：
  - `POST /api/v1/auth/register`、`POST /api/v1/auth/login`、`POST /api/v1/auth/logout`
  - `GET /api/v1/users/me`、`PUT /api/v1/users/me/password`
  - `GET/POST /api/v1/users`、`PUT/DELETE /api/v1/users/{id}`（管理员）
- **订阅管理**：
  - `POST/GET /api/v1/subscriptions`、`GET/PUT/DELETE /api/v1/subscriptions/{id}`
  - `POST /api/v1/subscriptions/{id}/refresh`、`GET /api/v1/subscriptions/{id}/usage`
- **节点管理**：
  - `GET /api/v1/nodes`、`GET/PUT/DELETE /api/v1/nodes/{id}`、`POST /api/v1/nodes/batch`
  - `POST /api/v1/nodes/{id}/test`、`POST /api/v1/nodes/test-batch`、`GET /api/v1/nodes/{id}/tests`
- **分组管理**：
  - `POST/GET /api/v1/groups`、`GET/PUT/DELETE /api/v1/groups/{id}`
  - `POST /api/v1/groups/{id}/nodes`、`DELETE /api/v1/groups/{id}/nodes/{node_id}`
- **配置转换**：
  - `GET /api/v1/config/formats`、`POST /api/v1/config/convert`、`POST /api/v1/config/export`
- **系统与运维**：
  - `GET /api/v1/dashboard/stats`、`GET /api/v1/tasks`、`GET /api/v1/logs`
  - `GET /api/v1/system/scheduler`、`POST /api/v1/system/scheduler/run`
  - `GET /api/v1/system/backup`、`POST /api/v1/system/backup/verify`
