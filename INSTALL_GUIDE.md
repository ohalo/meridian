# 子午 Meridian 安装和启动指南

## 📋 前置要求

✅ Docker Desktop（或 Docker Engine + Compose 插件）已安装并运行
✅ Git 已安装（用于克隆代码）

---

## 🚀 快速启动步骤

### 1. 进入项目目录
```bash
cd meridian
```

（目录以实际 clone 名为准）

### 2. 配置环境变量
```bash
cp .env.example .env
```

### 3. 编辑 .env 文件

先生成一个 Jupyter token：

```bash
openssl rand -hex 16
```

再用任意编辑器打开 `.env`，至少设置以下配置（`.env` 内容，勿在 shell 执行）：

```ini
# 【必填】Jupyter 访问 token（缺失时 docker compose up 会直接报错拒绝启动）
JUPYTER_TOKEN=<上面生成的 32 位 hex>

# 【可选】Flask session/JWT 签名密钥（留空 = 自动生成并持久化到
# ~/.meridian/secret_key；启用登录鉴权 AUTH_ENABLED=true 时
# 建议显式设置强密钥，如 openssl rand -hex 32）
SECRET_KEY=

# 【可选】关闭行情 bundle 自动更新
RQALPHA_BUNDLE_CRON=off
```

### 4. 启动 Docker Compose
```bash
docker compose up --build -d
```

**首次启动说明**：
- 会自动下载 RQAlpha 行情数据（约 1GB）
- 会构建 Flask + Vue 前端 + Jupyter 环境
- **首次启动需要 15-30 分钟**（取决于网速）

### 5. 检查启动状态
```bash
docker compose ps
```

在 `docker ps` 中确认服务状态：`mariadb`、`jupyter`、`backend` 均应为
`Up (healthy)`（backend 带 healthcheck，60s start_period 为 gunicorn 冷启动
加载重依赖预留宽限，属正常现象；负载高时偶发瞬时超时仅影响状态观感，
不影响运行）；`db-init` 是一次性初始化服务，最终显示
`Exited (0)` 即为正常，不会（也不应）显示 Up (healthy)。

### 6. 访问子午 Meridian 平台
打开浏览器，访问：
```
http://localhost:8088
```

---

## 🔐 安全边界（重要）

平台定位为**本机/家用内网单人使用**，产品决策为**默认无登录鉴权**
（`AUTH_ENABLED` 开关默认 `false` = 自动以管理员身份运行）。
因此**「谁能连上端口」是唯一安全边界**：

- 默认配置下，前端只发布到 `127.0.0.1:8088`（见 `docker-compose.yml`），
  **仅本机可访问**，局域网其他设备连不上。
- Jupyter 强制要求 `JUPYTER_TOKEN`（未设置时 compose 直接拒绝启动），
  杜绝空 token 裸奔。

### 开放局域网访问（可选，自担风险）

如需从局域网其他设备访问，编辑 `docker-compose.yml` 中 frontend 的
`ports`，去掉 `127.0.0.1:` 前缀：

```yaml
    ports:
      - "${FRONTEND_PORT:-8088}:80"     # 绑定所有网卡
```

> ⚠️ **警告**：`0.0.0.0` 绑定 = 本网段任意设备获得平台**全权操作**
> （无鉴权）：可执行任意策略代码（等同远程命令执行）、读取全部数据、
> 操作 Jupyter 终端。仅在你信任整个网段（家庭内网）时这样做；
> 公网暴露绝对禁止，除非先启用登录鉴权并加 TLS 反代。

### 重新启用登录鉴权（AUTH_ENABLED=true）

> ⚠️ **当前限制（先读这个）**：前端已完成免登录改造——没有登录页、
> 请求不注入 `Authorization` 头。开关置 `true` 后 **Web UI 所有请求都会
> 401，界面整体不可用**；只有 curl / API 直连可用（先 `POST /api/login`
> 拿 token，再带 `Authorization: <token>` 头调用）。恢复前端登录机制
> 另行排期，在此之前请让 `AUTH_ENABLED` 保持默认 `false`。

在 `.env` 中：

```bash
AUTH_ENABLED=true
SECRET_KEY=<openssl rand -hex 32 生成>
LOCAL_AUTH_MOBILE=admin
LOCAL_AUTH_PASSWORD=<强密码>
```

然后 `docker compose up -d --no-deps backend` 重建 backend 容器（env 变更时
必须执行，否则新环境变量不会注入）使其生效。`AUTH_ENABLED=true` 后所有
`/api/*` 接口（除 `/api/login`）都需要 `Authorization: <token>` 请求头。
账号凭据在首次初始化时写入数据库，请务必从一开始就使用强密码
（`.env.example` 自带的 `pass123456` 仅为占位示例）。`SECRET_KEY` 留空时
后端会自动生成并持久化到容器内 `~/.meridian/secret_key`，但显式设置
强密钥更可控（容器重建后自动生成文件会丢失，已签发 token 随之失效）。

---

## 📓 Jupyter 说明

- JupyterLab 经前端同源路径 `http://localhost:8088/jupyter` 代理访问，
  一般不需要（也不应）直接访问 8888 端口。
- **`JUPYTER_TOKEN` 为必填项**：compose 使用 `${JUPYTER_TOKEN:?...}` 插值，
  未设置或为空时 `docker compose up` 直接失败并提示生成方法
  （`openssl rand -hex 16`），不存在"空 token = 无鉴权"的启动路径。
- 容器内 Jupyter 仍以 root 运行（`--allow-root`，镜像基础约束），
  对外仅暴露 nginx 同源代理 + token 校验。

---

## 📊 平台功能说明

### 主要模块
1. **策略管理**: 创建、编辑、删除策略
2. **回测引擎**: 基于 RQAlpha 的 A 股日线回测
3. **Jupyter 工作台**: 数据研究和分析
4. **可视化界面**: Vue 3 前端，支持策略结果图表展示

### 数据说明
- **行情数据范围**: 2005-01 至 2026-02
- **数据更新**: 默认每月 1 日自动更新
- **数据存储**: Docker volume（重建容器不丢失）

---

## 🔧 常用操作

### 查看日志
```bash
docker compose logs -f
```

### 停止服务
```bash
docker compose down
```

### 重启服务
```bash
docker compose restart
```

### 重新构建（代码修改后）
```bash
docker compose up --build -d
```

---

## ⚠️ 注意事项

1. **首次启动必须等待数据下载完成**
   - 行情下载在 `backend` 容器 entrypoint 内异步执行
   - 查看日志：`docker compose logs -f backend`
   - bundle 就绪后平台功能才完整

2. **数据持久化**
   - 所有数据在 Docker volume 中
   - 执行 `docker compose down -v` 会**删除所有数据**

3. **资源要求**
   - 最低 8GB RAM
   - 至少 5GB 可用硬盘空间
   - 推荐 SSD 硬盘

4. **端口占用**
   - 前端：`127.0.0.1:8088`（默认仅本机；`FRONTEND_PORT` 可改端口）
   - 后端 API：容器内 `:54321`（仅经 nginx `/api` 反代访问，不单独发布端口）
   - Jupyter：容器内 `:8888`（仅经 nginx `/jupyter` 反代访问，不单独发布端口）

---

## 🐛 常见问题

### Q1: 页面显示数据未就绪 / 等待数据加载
**A**: RQAlpha 行情数据正在下载，请等待 15-30 分钟（日志见 `docker compose logs -f backend`）

### Q2: 前端页面无法访问
**A**: 检查 Docker 容器状态
```bash
docker compose ps
```
如果前端容器未启动，查看日志：
```bash
docker compose logs frontend
```
另外确认你是从本机浏览器访问（默认仅绑定 127.0.0.1）；局域网设备访问见上文「开放局域网访问」。

### Q3: 如何手动触发数据更新？
**A**: 进入 backend 容器执行
```bash
docker compose exec backend /app/docker-entrypoint.sh bundle-update
```

### Q4: docker compose up 报错 "JUPYTER_TOKEN 必填"
**A**: 在 `.env` 中设置 `JUPYTER_TOKEN`（`openssl rand -hex 16` 生成），这是防
止 Jupyter 无鉴权启动的硬性检查。

---

## 📚 进一步学习

- **子午 Meridian 官方文档**: 本仓库 `README.md`（功能总览）与 `docs/` 目录
- **RQAlpha 文档**: https://rqalpha.readthedocs.io/
- **示例策略**: 平台内置 demo 策略，可直接运行

---

## ✅ 验证安装成功

1. 访问 `http://localhost:8088`
2. 看到策略列表页面（默认无登录；若启用了 AUTH_ENABLED 则先登录）
3. 点击 "运行" 按钮执行 demo 策略
4. 查看回测结果和可视化图表

**安装完成！🎉**
