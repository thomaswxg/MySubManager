# MySub Manager 部署指南

## 1. 本地开发启动
### 后端（Python + FastAPI）
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# 建议在 .env 中生成并配置 SUBSCRIPTION_ENCRYPTION_KEY 与 JWT_SECRET_KEY
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 前端（React + TypeScript）
```powershell
cd frontend
npm install
npm run dev
```
若已执行 `npm run build` 生成 `frontend/dist`，直接访问后端 `http://127.0.0.1:8000` 即可同时使用 Web 界面与 `/docs` API 文档。

## 2. Docker + PostgreSQL + Nginx 正式部署
1. 在 `deploy/` 目录准备 HTTPS 证书 `deploy/certs/fullchain.pem` 与 `deploy/certs/privkey.pem`。
2. 设置环境变量 `POSTGRES_PASSWORD`、`SUBSCRIPTION_ENCRYPTION_KEY`、`JWT_SECRET_KEY`。
3. 执行：
```bash
cd deploy
docker compose up -d --build
```
注意：`app` 容器保持 `--workers 1` 以保证 APScheduler 定时更新任务仅单实例运行，防止重复拉取订阅。
