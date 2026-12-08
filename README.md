# MySub Manager - 网络代理订阅管理器

基于 **Python FastAPI + SQLAlchemy + React + TypeScript + Ant Design** 构建的网络代理订阅集中管理平台。

## 主要功能
- **多用户与权限隔离**：支持注册、登录、退出（JWT 吊销）、修改密码，以及 `admin` / `user` / `readonly` 角色和数据归属隔离。
- **订阅管理与凭据加密**：Fernet 对称加密存储订阅地址及节点认证信息，支持手动/定时自动更新，更新失败保留历史有效节点并支持指数退避重试。
- **SSRF 安全防护**：校验 URL 协议、拦截内网/环回/云元数据地址、DNS 解析核验及重定向逐跳校验、响应大小与超时限制。
- **多协议与多格式解析**：支持 Clash YAML、sing-box JSON、V2Ray Base64 及 `vmess://`、`vless://`、`trojan://`、`ss://`、`socks5://` 分享链接。
- **Xray 入站与客户端中心**：参考 3X-UI 的入站/客户端模型，管理 VLESS、VMess、Trojan、Shadowsocks、SOCKS5 入站；每个客户端独立生成凭据、分享链接、订阅 token、流量配额、到期时间、IP 限制和在线状态。
- **客户端级订阅交付**：单个 Xray 客户端可分别输出 Clash/Mihomo、sing-box 或 V2Ray Base64，根据 User-Agent 自动识别格式；禁用、到期或超额客户端停止下发。
- **节点筛选与自定义分组**：按订阅/地区/协议/状态筛选、延迟排序、批量启停与多对多分组管理。
- **配置转换与校验**：一键转换并导出校验后的 Clash YAML 与 sing-box JSON 配置。
- **延迟测试**：支持并发受控的 TCP 连通性测试及基于 `sing-box` 核心的实际代理链路延迟测试。
- **流量与到期解析**：解析 `subscription-userinfo` 响应头，缺失数据时明确展示“暂无数据”。
- **审计日志与备份**：操作日志脱敏记录，支持管理员导出和校验备份快照。

## 目录结构
- `backend/`：FastAPI 后端服务与自动化测试
- `frontend/`：React + TypeScript + Ant Design 前端页面
- `deploy/`：Dockerfile、docker-compose 与 Nginx HTTPS 配置
- `docs/`：架构、数据库、API 与部署文档

> Xray 入站/客户端模块负责管理期望配置、客户端凭据和订阅交付，不会直接操作远程 Xray 进程。将配置应用到 3X-UI/Xray 节点仍需要通过节点 API、配置下发代理或后续 Agent 集成完成。
