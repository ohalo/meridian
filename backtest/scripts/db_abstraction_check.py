#!/usr/bin/env python3
"""数据库抽象层手工冒烟脚本（非 unittest 用例——故不叫 test_*）。

T7 正名：原 backtest/test_database_abstraction.py 是打真实库的 print
脚本却顶着 test_* 文件名，裸 `python -m unittest discover`（从 backtest/
根目录）或 pytest 都会把它收进收集面。实际上它一直在基线命令
`discover -s tests` 的起始目录之外、不计入用例数；其价值是「部署/迁移
后对真实本地库手工核验三库连通与内容」，与 tests/ 内对 app/database
的断言式覆盖（tempdir 隔离、CI 可跑）互补，不互相替代。

手工运行（在 backtest/ 目录下，需本地库已有真实数据）：
    .venv/bin/python scripts/db_abstraction_check.py
检查项：get_db_type；market_data（表清单 / market_data_tasks 行数 /
cron 配置）；auth（users 行数）；backtest_meta（表清单）。
退出码 0 = 全部通过，非 0 = 异常并打印 traceback。
"""
import sys
from pathlib import Path

# scripts/ → backtest/（app 包的导入根）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from flask import Flask
from app.config import CONFIG
from app.database import get_db_connection, get_db_type


def run_check():
    """Smoke-check the database abstraction layer against local SQLite."""
    print("=" * 60)
    print("Testing Database Abstraction Layer")
    print("=" * 60)

    # Create Flask app
    app = Flask(__name__)
    app.config.from_object(CONFIG['production'])

    with app.app_context():
        # Test 1: Get database type
        print("\n[Test 1] Get database type")
        db_type = get_db_type()
        print(f"✓ Database type: {db_type}")
        assert db_type == 'sqlite', f"Expected 'sqlite', got '{db_type}'"

        # Test 2: Connect to market_data database
        print("\n[Test 2] Connect to market_data database")
        with get_db_connection('market_data') as db:
            print(f"✓ Connected to: {db.config.sqlite_path}")

            # Test 3: Query tables
            print("\n[Test 3] Query database tables")
            tables = db.fetchall(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
            print(f"✓ Found {len(tables)} tables:")
            for table in tables:
                print(f"  - {table['name']}")

            # Test 4: Query market_data_tasks
            print("\n[Test 4] Query market_data_tasks table")
            result = db.fetchone(
                "SELECT COUNT(*) as count FROM market_data_tasks"
            )
            print(f"✓ Tasks count: {result['count']}")

            # Test 5: Query cron config
            print("\n[Test 5] Query cron config")
            config_row = db.fetchone(
                "SELECT * FROM market_data_cron_config WHERE id = 1"
            )
            if config_row:
                print(f"✓ Cron enabled: {config_row['enabled']}")
                print(f"✓ Cron expression: {config_row['cron_expression']}")
            else:
                print("✓ No cron config found (expected for new install)")

        # Test 6: Connect to auth database
        print("\n[Test 6] Connect to auth database")
        with get_db_connection('auth') as db:
            print(f"✓ Connected to: {db.config.sqlite_path}")

            # Query users
            result = db.fetchone("SELECT COUNT(*) as count FROM users")
            print(f"✓ Users count: {result['count']}")

        # Test 7: Connect to backtest_meta database
        print("\n[Test 7] Connect to backtest_meta database")
        with get_db_connection('backtest_meta') as db:
            print(f"✓ Connected to: {db.config.sqlite_path}")

            # Query rename mappings
            tables = db.fetchall(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
            print(f"✓ Found {len(tables)} tables")

    print("\n" + "=" * 60)
    print("✅ All checks passed!")
    print("=" * 60)


if __name__ == '__main__':
    try:
        run_check()
    except Exception as e:
        print(f"\n❌ Check failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
