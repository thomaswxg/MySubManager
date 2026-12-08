# MySub Manager 系统架构说明

## 1. 总体架构
MySub Manager 采用前后端分离架构：
- **前端**：React + TypeScript + Ant Design（构建产物由 Vite 输出至 `frontend/dist`，生产及本地单进程模式亦可由 FastAPI 静态托管）。
- **后端**：Python + FastAPI + SQLAlchemy + Pydantic + Cryptography + HTTPX + APScheduler。
- **数据库**：开发阶段默认 SQLite（`backend/data/mysub.db`），生产环境通过 `DATABASE_URL` 无缝切换至 PostgreSQL。

## 2. 后端模块职责
- `app/core/`：环境配置、Fernet 凭据加解密、bcrypt 密码哈希、JWT 签发与校验、SSRF 防护、日志脱敏、APScheduler 单实例定时调度器。
- `app/database/`：SQLAlchemy 引擎与 9+1 张业务数据表模型。
- `app/parsers/`：统一节点模型 `UnifiedNode` 与可扩展解析器（`ClashParser`、`SingboxParser`、`V2RayParser`）。
- `app/converters/`：配置转换器（`ClashConverter`、`SingboxConverter`）及语法/结构校验。
- `app/services/`：订阅拉取与事务同步、节点查询与批量操作、配置转换、TCP/sing-box 延迟测试、操作审计、备份导出校验。
- `app/api/`：`/api/v1` REST API 路由、权限依赖与速率限制。

## 3. Xray 入站与客户端控制面
- `xray_inbounds` 保存与 3X-UI 类似的入站期望状态：协议、地址、端口、TCP/WS/gRPC、TLS/REALITY、SNI、Flow 等。
- `xray_clients` 保存每个客户端的独立身份和策略，协议凭据与订阅 token 均加密存储；token 只保存哈希用于公开查询。
- 客户端分享链接和 `/sub/client/<token>` 订阅由统一节点模型动态生成，因此 Clash、sing-box 和 V2Ray URI 使用同一套凭据与传输参数。
- 流量、到期或停用状态会在公开订阅入口实时校验；`/api/v1/xray/clients/{id}/traffic` 可由 3X-UI 集成器或后续 Agent 上报统计数据。
- 当前模块是配置和客户端管理控制面，不包含修改远程 Xray 配置、启停进程或内核对账能力。运行时落地应通过独立 Agent 或 3X-UI API 适配层完成。
