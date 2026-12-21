# Jupyter 使用说明

## 安装

后端的 `requirements.txt` 已包含 Jupyter 相关依赖。推荐在后端虚拟环境内安装：

```bash
cd backtest
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 启动 Jupyter Lab

下面命令与后端 Research 模块保持一致（Docker 部署口径：只绑回环 + 强制
token，经 nginx 同源代理访问）：

```bash
# token 必填：openssl rand -hex 16 生成（与 Docker 部署的 JUPYTER_TOKEN 同规则）
jupyter lab --ip 127.0.0.1 --port 8888 --no-browser \
  --ServerApp.base_url=/jupyter \
  --ServerApp.root_dir=/opt/meridian/backtest/research/notebooks \
  --ServerApp.token=<上面生成的 token> \
  --ServerApp.password=
```

说明：
- `base_url` 必须与 `RESEARCH_NOTEBOOK_PROXY_BASE` 一致（默认 `/jupyter`）。
- `root_dir` 必须与 `RESEARCH_NOTEBOOK_ROOT_DIR` 一致。
- **不要**用 `--ip 0.0.0.0` + 空 token 的裸奔组合：那等于把可执行终端
  开放到整个网段。Docker 部署里 compose 用 `${JUPYTER_TOKEN:?}` 插值，
  token 未设置/为空时直接拒绝启动，不存在"空 token = 无鉴权"路径；
  手动部署请保持同样的回环 + 强制 token 口径。

## 界面语言（中文）

JupyterLab 的中文界面靠语言包，缺包就只剩英文：

- `backtest/requirements.txt` 里 `jupyterlab-language-pack-zh-CN==4.5.post3`
  （次版本要跟 `jupyterlab==4.5.x` 对齐，升级 JupyterLab 时同步换包版本）
- 默认语言由镜像内的 `backtest/jupyter/overrides.json` 钉成 `zh_CN`
  （schema 是 `@jupyterlab/translation-extension:plugin` 的 `locale` 键；
  `"default"` = 跟随浏览器语言）
- 个人临时切换：JupyterLab 里 Settings → Language；该选择写在容器内
  `/root/.jupyter`，**不在 volume 里**，重建容器后回到 `overrides.json` 的默认值

## 后端配置

在 `backtest/.env.wsgi` 中配置（token 须与 Jupyter 服务端的
`--ServerApp.token` 一致；Docker 部署由 compose 注入 `JUPYTER_TOKEN`）：

```bash
RESEARCH_NOTEBOOK_ROOT_DIR='/opt/meridian/backtest/research/notebooks'
RESEARCH_NOTEBOOK_PROXY_BASE='/jupyter'
RESEARCH_NOTEBOOK_API_BASE='http://127.0.0.1:8888/jupyter'
RESEARCH_NOTEBOOK_API_TOKEN='<与 ServerApp.token 相同的 token>'
```

## systemd 服务（可选）

可创建 `/etc/systemd/system/jupyter-backtest.service`：

```ini
[Unit]
Description=子午 Meridian Jupyter Lab
After=network.target

[Service]
Type=simple
User=app
WorkingDirectory=/opt/meridian/backtest
# JUPYTER_TOKEN 必填（openssl rand -hex 16 生成），与 Docker 部署同口径
Environment=JUPYTER_TOKEN=<生成的 token>
ExecStart=/opt/meridian/backtest/.venv/bin/jupyter lab --ip=127.0.0.1 --port=8888 --no-browser --ServerApp.base_url=/jupyter --ServerApp.root_dir=/opt/meridian/backtest/research/notebooks --ServerApp.token=${JUPYTER_TOKEN} --ServerApp.password=
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

启用与查看日志：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now jupyter-backtest
sudo journalctl -u jupyter-backtest -f
```

## 示例 Notebook

示例位于：`docs/notebooks/example.ipynb`。
