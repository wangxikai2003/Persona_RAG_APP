# Persona APP

Vue 3 + TypeScript + Vite 前端，以及 **`backend/`** 中的 FastAPI 服务。开发与运行方式见 `backend/README.md` 与仓库根 `.env.example` / `backend/.env.example`（密钥仅放本地 `.env`，勿提交）。

## 推到 GitHub（仅 APP 目录作独立仓库）

在 GitHub 上新建**空仓库**（不要勾选自动添加 README），然后在本地执行：

```bash
cd /path/to/APP   # 本仓库已为独立 git 仓库
git remote add origin https://github.com/<用户名>/<仓库名>.git
git branch -M main
git push -u origin main
```

若更喜欢 SSH：`git remote add origin git@github.com:<用户名>/<仓库名>.git`

首次推送需在浏览器或终端完成 GitHub 登录/凭据。**勿**向仓库推送真实 API Key：`node_modules`、`dist`、`backend/data/databases.json`、向量与上传文件等已通过 `.gitignore` 忽略。
