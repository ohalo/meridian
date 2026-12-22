workers = 2
threads = 2
# 本机开发入口：默认只绑定 127.0.0.1（平台默认无登录鉴权，端口绑定即安全边界）。
# 局域网访问需显式改回 0.0.0.0 —— 那意味着本网段任意设备全权操作，勿轻易打开。
bind = '127.0.0.1:54321'
daemon = 'true'
worker_class = 'sync'
worker_connections = 10
pidfile = './.gunicorn/gunicorn.pid'
accesslog = './.gunicorn/access.log'
errorlog = './.gunicorn/error.log'
loglevel = 'error'
