#!/opt/anaconda3/bin/python3
#coding: utf8

from .config import CONFIG, ensure_app_secret_key


def create_app(config_name):
    from .api.login_api import bp_login
    from .api.runs_api import bp_runs
    from .api.strategy_files_api import bp_strategy_files
    from .api.research_api import bp_research
    from .api.system_api import bp_system
    from .api.market_data_api import bp_market_data
    from .api.packages_api import bp_packages
    from .api.paper_api import bp_paper
    from .api.batch_api import bp_batch
    from .api.vibe_api import bp_vibe
    from .api.internal_api import bp_internal
    from .api.agent_api import bp_agent
    from .api.strategies_api import bp_strategies
    from .api.report_api import bp_report
    from .backtest.services.runner import ensure_default_demo_strategy
    from .database import get_db_connection, get_db_type
    from .market_data.scheduler import init_scheduler, init_paper_scheduler
    from flask import Flask
    from flask_cors import CORS

    app = Flask(__name__)
    CORS(app, supports_credentials=True)
    app.config.from_object(CONFIG[config_name])
    from app.home_paths import ensure_agent_home
    ensure_agent_home()  # 改名迁移一次性搬运（幂等；规格 §7.1）
    # SECRET_KEY 为空时自动生成并持久化到 ~/.meridian/secret_key
    # （跨 gunicorn worker 复用同一密钥）；AUTH_ENABLED 与否都要执行
    ensure_app_secret_key(app)

    app.register_blueprint(bp_login)
    app.register_blueprint(bp_runs)
    app.register_blueprint(bp_strategy_files)
    app.register_blueprint(bp_research)
    app.register_blueprint(bp_system)
    app.register_blueprint(bp_market_data)
    app.register_blueprint(bp_packages)
    app.register_blueprint(bp_paper)
    app.register_blueprint(bp_batch)
    app.register_blueprint(bp_vibe)
    app.register_blueprint(bp_internal)
    app.register_blueprint(bp_agent)
    app.register_blueprint(bp_strategies)
    app.register_blueprint(bp_report)

    try:
        with app.app_context():
            # ---- 嵌入式 agent：回收上次进程消亡遗留的孤儿任务 ----
            # daemon 执行线程随 worker 消亡后 meta 永远 running（挤占并发
            # 额度）；仅 pid 已死的标 interrupted，pid 存活（可能在其他
            # gunicorn worker 上跑）绝不动。失败不阻断 app 启动。
            try:
                from app.agent import runner as agent_runner
                recovered = agent_runner.recover_orphan_tasks()
                if recovered:
                    app.logger.info(
                        "agent orphan tasks recovered: %s", recovered)
            except Exception:
                app.logger.exception("agent orphan task recovery failed")
            ensure_default_demo_strategy()
            # Initialize database schema before background services start.
            from .market_data.db_init import init_database, init_database_with_connection
            from .market_data.utils import get_market_data_db_path
            from .api.packages_api import refresh_packages_cache
            db_path = get_market_data_db_path()
            db_path.parent.mkdir(parents=True, exist_ok=True)
            if get_db_type() == "mariadb":
                with get_db_connection("market_data") as db:
                    init_database_with_connection(db)
            else:
                init_database(db_path)
            init_scheduler()
            # ---- 模拟实盘（Paper Trading）----
            # 建表 → 注册每日 cron（PAPER_TRADE_CRON，默认工作日 15:30）
            # → 后台补跑停机期间错过的交易日（PAPER_CATCHUP_ON_STARTUP）。
            from app.database import DatabaseConfig
            from app.paper.db import get_paper_db_path, init_paper_database
            paper_path = get_paper_db_path()
            paper_path.parent.mkdir(parents=True, exist_ok=True)
            paper_cfg = DatabaseConfig.from_flask_config("paper").to_dict()
            if get_db_type() == "mariadb":
                with get_db_connection(config_dict=paper_cfg) as db:
                    init_paper_database(db)
            else:
                with get_db_connection("paper") as db:
                    init_paper_database(db)
            init_paper_scheduler()
            # ---- 盘中 supervisor（计划 B：minute/tick 账户常驻 runner）----
            # APScheduler interval job + flock 单实例（gunicorn workers=2
            # 双进程调度器都触发，文件锁保证只有一个真正执行）；
            # 总开关 PAPER_INTRADAY_ENABLED 默认关——tick 首行即跳过
            try:
                from app.paper.supervisor import init_intraday_supervisor
                init_intraday_supervisor()
            except Exception:
                app.logger.exception("intraday supervisor init failed")
            # ---- 批量回测（聚宽语料库）----
            # 仅建表；执行由前端手动触发（/api/batch/start 后台线程）
            from app.batch.db import get_batch_db_path, init_batch_database
            batch_path = get_batch_db_path()
            batch_path.parent.mkdir(parents=True, exist_ok=True)
            with get_db_connection("batch") as db:
                init_batch_database(db)
            if app.config.get("PAPER_CATCHUP_ON_STARTUP", True):
                from app.paper.engine import run_daily_for_all_accounts
                import threading

                def _paper_startup_catchup():
                    # 每个 gunicorn worker 启动都会触发补跑：用文件锁让多进程里
                    # 只有一个真正执行（聚宽策略补跑要起 rqalpha 子进程，重复
                    # 执行既浪费算力又会同时重写同一账户的 paper 数据）
                    lock_handle = None
                    try:
                        import fcntl
                        lock_handle = open(paper_path.parent
                                           / "paper_catchup.lock", "a+")
                        fcntl.flock(lock_handle,
                                    fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except (ImportError, OSError):
                        if lock_handle is not None:
                            lock_handle.close()
                        app.logger.info(
                            "paper startup catchup skipped（其他 worker 正在补跑）")
                        return
                    try:
                        # push app context：引擎加载策略需要 runner 读
                        # current_app.config（后台线程无请求上下文）
                        with app.app_context():
                            results = run_daily_for_all_accounts(paper_cfg,
                                                                 source="startup")
                        if results:
                            app.logger.info(
                                "paper startup catchup finished: %s",
                                [(r.get("account_id", "?")[:8], r.get("status"))
                                 for r in results],
                            )
                    except Exception:
                        app.logger.exception("paper startup catchup failed")
                    finally:
                        lock_handle.close()

                threading.Thread(target=_paper_startup_catchup,
                                 name="paper-startup-catchup", daemon=True).start()
            # Check for a newer RQAlpha bundle in the background (startup sync).
            # The monthly APScheduler cron (market_data_cron_config) covers the
            # scheduled path; this catches months missed while the app was down.
            from app.market_data.bundle_sync import startup_bundle_check
            import threading
            threading.Thread(target=startup_bundle_check, args=(10,), daemon=True).start()
            # Initialize Python packages cache
            refresh_packages_cache()
    except Exception:
        app.logger.exception("failed to initialize app")

    return app
