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
