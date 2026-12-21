"""Python packages management API endpoints."""
from flask import Blueprint, jsonify
import subprocess
import sys
import json
import logging
from datetime import datetime

from app.auth import auth_required
from app.database import get_db_connection

bp_packages = Blueprint('packages', __name__, url_prefix='/api/packages')

logger = logging.getLogger(__name__)


def refresh_packages_cache():
    """Refresh Python packages cache in database."""
    try:
        # 必须用当前解释器的 pip：裸 'pip' 按 PATH 解析，本地 gunicorn
        # 从 pyenv/homebrew shell 拉起时会扫到系统 Python 的包（实测页面
        # 曾显示 Homebrew 172 个而非后端 venv 的 159 个，Flask/rqalpha 皆缺）。
        result = subprocess.run(
            [sys.executable, '-m', 'pip', 'list', '--format=json'],
            capture_output=True,
            text=True,
            timeout=10
        )

        if result.returncode != 0:
            return False

        packages = json.loads(result.stdout)
        updated_at = datetime.utcnow().isoformat()

        with get_db_connection('market_data') as db:
            db.begin_transaction()
            db.execute("DELETE FROM python_packages")
            db.executemany(
                "INSERT INTO python_packages (package_name, version, updated_at) VALUES (?, ?, ?)",
                [(pkg['name'], pkg['version'], updated_at) for pkg in packages],
            )
            db.commit()

        return True

    except Exception as e:
        print(f"Failed to refresh packages cache: {e}")
        return False


@bp_packages.route('/list', methods=['GET'])
@auth_required
def list_packages():
    """List all installed Python packages from cache."""
    try:
        with get_db_connection('market_data') as db:
            packages = db.fetchall("""
                SELECT package_name as name, version, updated_at
                FROM python_packages
                ORDER BY package_name
            """)

        updated_at = packages[0]['updated_at'] if packages else None

        return jsonify({
            'packages': [{'name': p['name'], 'version': p['version']} for p in packages],
            'updated_at': updated_at
        }), 200

    except Exception as exc:
        # 收口：DB/驱动细节（表名/路径）只进日志，响应回通用文案
        logger.exception('查询包列表失败', exc_info=exc)
        return jsonify({'error': '查询包列表失败'}), 500


@bp_packages.route('/refresh', methods=['POST'])
@auth_required
def refresh_packages():
    """Manually refresh Python packages cache."""
    try:
        success = refresh_packages_cache()
        if success:
            return jsonify({'message': '包列表已刷新'}), 200
        else:
            return jsonify({'error': '刷新失败'}), 500
    except Exception as exc:
        logger.exception('刷新包列表失败', exc_info=exc)
        return jsonify({'error': '刷新失败'}), 500
