# -*- coding: utf-8 -*-
"""scripts/migrate-to-meridian.sh 的 dry-run 必须是**真只读校验**。

钉住 2026-12-20 W13 收口的缺陷：旧版 dry-run 把读语句也 stub 成 echo，预检
`run_sql "SHOW DATABASES LIKE …" | grep -q "$OLD_DB"` 命中的正是自己打印的计划文本
→ 预检永真、全程不碰库却照样打 OK，「迁移前已校验」是假证据。

本机与 CI 都没有真 mariadb，故用假 `docker` shim 顶掉容器通道：shim 按 fixture
回答只读查询，并把收到的每一条 argv 记进日志——
- dry-run：日志里只准出现 SELECT/SHOW，且不得出现 mariadb-dump/restore/mv；
- 执行态：日志里必须出现建库授权与 restore（证明只读收口没把真迁移改废）。
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "migrate-to-meridian.sh"

SHIM = """#!/usr/bin/env bash
set +e
log="$FAKE_LOG"
fix="$FAKE_FIXTURE"
printf '%s\\n' "$*" >> "$log"
sql=""
for a in "$@"; do sql="$a"; done

case "$*" in
  *mariadb-dump*)
    printf 'CREATE DATABASE `legacydb`;\\nUSE `legacydb`;\\nCREATE TABLE `t1` (a int);\\nINSERT INTO `t1` VALUES (1);\\n'
    exit 0 ;;
esac

# restore 通道：mariadb -uroot -p… meridian < dump（末参是库名，stdin 收 dump）
for a in "$@"; do
  case "$a" in
    meridian|legacydb)
      n=$(cat | tee "$FAKE_RESTORE_FILE" | wc -c | tr -d ' ')
      printf 'RESTORE bytes=%s\\n' "$n" >> "$log"
      exit 0 ;;
  esac
done

case "$sql" in
  *"SHOW DATABASES LIKE "*)
    name=$(printf '%s' "$sql" | sed -E "s/.*LIKE '([^']*)'.*/\\1/")
    if grep -q "^db $name$" "$fix"; then echo "$name"; fi
    exit 0 ;;
  *"information_schema.tables"*)
    schema=$(printf '%s' "$sql" | sed -E "s/.*table_schema='([^']*)'.*/\\1/")
    rows=$(awk -v db="$schema" '$1=="tables" && $2==db { for (i=3;i<=NF;i++) if ($i!="") print $i }' "$fix")
    case "$sql" in
      *"COUNT(*)"*) printf '%s\\n' "$rows" | grep -c . ;;
      *) printf '%s\\n' "$rows" ;;
    esac
    exit 0 ;;
  *"COUNT(*) FROM "*)
    db=$(printf '%s' "$sql" | sed -E 's/.*FROM `([^`]*)`\\.`[^`]*`.*/\\1/')
    tab=$(printf '%s' "$sql" | sed -E 's/.*FROM `[^`]*`\\.`([^`]*)`.*/\\1/')
    awk -v d="$db" -v t="$tab" '$1=="rows" && $2==d && $3==t {print $4}' "$fix"
    exit 0 ;;
esac
exit 0
"""


def _fixture(dbs, tables, rows):
    lines = ["db %s" % d for d in dbs]
    lines += ["tables %s %s" % (db, " ".join(ts)) for db, ts in tables.items()]
    lines += ["rows %s %s %s" % (db, t, n) for (db, t), n in rows.items()]
    return "\n".join(lines) + "\n"


class MigrateDryRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        (self.home / ".legacy-home").mkdir(parents=True)
        (self.home / ".legacy-home" / "note.txt").write_text("legacy", encoding="utf-8")
        self.bindir = self.root / "bin"
        self.bindir.mkdir()
        shim = self.bindir / "docker"
        shim.write_text(SHIM, encoding="utf-8")
        shim.chmod(0o755)
        self.log = self.root / "docker.log"
        self.restore = self.root / "restore.sql"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, args, fixture, *, compose="docker compose", old_db="legacydb",
             legacy_home=True):
        fixture_path = self.root / "fixture.txt"
        fixture_path.write_text(fixture, encoding="utf-8")
        env = dict(os.environ)
        env["HOME"] = str(self.home)
        env["FAKE_LOG"] = str(self.log)
        env["FAKE_FIXTURE"] = str(fixture_path)
        env["FAKE_RESTORE_FILE"] = str(self.restore)
        env["PATH"] = f"{self.bindir}{os.pathsep}{env.get('PATH', '')}"
        env["COMPOSE"] = compose   # 容器通道可覆写：既要能喂假 docker，也要能演「二进制不存在」
        # 源库名/旧家目录必须显式传参（脚本不内置历史项目名）
        if old_db is None:
            env.pop("OLD_DB", None)
        else:
            env["OLD_DB"] = old_db
        if legacy_home:
            env["LEGACY_HOME"] = str(self.home / ".legacy-home")
        else:
            env.pop("LEGACY_HOME", None)
        proc = subprocess.run(
            ["bash", str(SCRIPT), *args],
            capture_output=True, text=True, errors="replace", env=env, timeout=120,
        )
        log = self.log.read_text(encoding="utf-8") if self.log.exists() else ""
        return proc.returncode, proc.stdout + proc.stderr, log

    def test_dry_run_reads_real_values_and_writes_nothing(self):
        fixture = _fixture(
            ["legacydb"],
            {"legacydb": ["t1", "t2", "t3"]},
            {("legacydb", "t1"): 10, ("legacydb", "t2"): 20, ("legacydb", "t3"): 5},
        )
        code, out, log = self._run(["--dry-run"], fixture)
        self.assertEqual(code, 0, out)
        self.assertIn("源库 legacydb: 3 表", out)
        self.assertIn("目标 meridian: 不存在（执行阶段创建）", out)
        self.assertIn("基线 t2: old=20", out)          # 真值来自 fixture，不是 echo 自证
        self.assertIn("OK(只读校验通过)", out)
        self.assertIn("PLAN(未执行)", out)
        for line in log.splitlines():
            if " -e " not in line:
                continue
            sql = line.split(" -e ", 1)[1]
            self.assertRegex(sql.lstrip(), r"^(SELECT|SHOW)\b")
        self.assertNotIn("mariadb-dump", log)
        self.assertNotIn("RESTORE", log)
        self.assertNotIn("CREATE DATABASE", log)
        self.assertTrue((self.home / ".legacy-home").is_dir())
        self.assertFalse((self.home / ".meridian").exists())

    def test_dry_run_fails_when_source_db_missing(self):
        # 旧版在这里必「通过」（grep 命中的是自己的计划文本）——本例即变异检验
        code, out, _log = self._run(["--dry-run"], _fixture(["somedb"], {}, {}))
        self.assertNotEqual(code, 0)
        self.assertIn("FAIL: 源库 legacydb 不存在", out)

    def test_dry_run_fails_when_source_db_empty(self):
        fixture = _fixture(["legacydb"], {"legacydb": []}, {})
        code, out, _log = self._run(["--dry-run"], fixture)
        self.assertNotEqual(code, 0)
        self.assertIn("无迁移对象", out)

    def test_dry_run_reports_existing_target_drift_as_warning(self):
        fixture = _fixture(
            ["legacydb", "meridian"],
            {"legacydb": ["t1", "t2"], "meridian": ["t1", "t2"]},
            {("legacydb", "t1"): 10, ("meridian", "t1"): 7,
             ("legacydb", "t2"): 3, ("meridian", "t2"): 3},
        )
        code, out, log = self._run(["--dry-run"], fixture)
        self.assertEqual(code, 0, out)                 # 未导入期的漂移只 WARN
        self.assertIn("DRIFT t1: old=10 new=7", out)
        self.assertIn("WARN: 目标库已存在且与源库行数漂移", out)
        self.assertNotIn("CREATE DATABASE", log)

    def test_real_run_writes_and_moves(self):
        fixture = _fixture(
            ["legacydb"],
            {"legacydb": ["t1"]},
            {("legacydb", "t1"): 10},
        )
        code, out, log = self._run([], fixture)
        self.assertEqual(code, 0, out)
        self.assertIn("OK: meridian 迁移完成", out)
        self.assertIn("CREATE DATABASE IF NOT EXISTS `meridian`", log)
        self.assertIn("GRANT ALL PRIVILEGES", log)
        self.assertIn("RESTORE bytes=", log)
        dump = self.restore.read_text(encoding="utf-8")
        self.assertIn("USE `meridian`", dump)          # 库名改写生效
        self.assertNotIn("CREATE DATABASE `legacydb`", dump)
        self.assertFalse((self.home / ".legacy-home").exists())
        self.assertTrue((self.home / ".meridian" / "note.txt").is_file())

    def test_fails_fast_when_compose_binary_missing(self):
        # 旧版在容器不可达时靠 grep 假通过；现在必须先钉可执行性，别把环境问题写成校验结论
        fixture = _fixture(["legacydb"], {"legacydb": ["t1"]}, {("legacydb", "t1"): 1})
        code, out, _log = self._run(["--dry-run"], fixture, compose="no-such-compose-bin")
        self.assertEqual(code, 1)
        self.assertIn("FAIL: 找不到", out)

    def test_missing_old_db_fails_fast(self):
        # 脚本不内置历史项目名：OLD_DB 未给必须直接失败，不能猜库
        code, out, _log = self._run(["--dry-run"], _fixture(["legacydb"], {}, {}),
                                    old_db=None)
        self.assertNotEqual(code, 0)
        self.assertIn("必须显式指定源库名", out)

    def test_real_run_skips_home_move_without_legacy_home(self):
        fixture = _fixture(["legacydb"], {"legacydb": ["t1"]}, {("legacydb", "t1"): 10})
        code, out, _log = self._run([], fixture, legacy_home=False)
        self.assertEqual(code, 0, out)
        self.assertIn("跳过（未设 LEGACY_HOME", out)
        self.assertTrue((self.home / ".legacy-home").exists())

    def test_unknown_argument_rejected(self):
        code, out, _log = self._run(["--dryrun"], _fixture(["legacydb"], {}, {}))
        self.assertEqual(code, 2)
        self.assertIn("用法:", out)


if __name__ == "__main__":
    unittest.main()
