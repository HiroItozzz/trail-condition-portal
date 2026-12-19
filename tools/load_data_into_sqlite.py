import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from get_gstorage_dumpfile import run_pg_restore, save_blob

PROJECT_DIR = Path(__file__).resolve().parent.parent
COMPOSE_FILE = PROJECT_DIR / "docker-compose.yml"
BASE_COMPOSE_CMD = ["docker", "compose", "-f", str(COMPOSE_FILE)]

os.chdir(PROJECT_DIR)


@contextmanager
def start_container():
    subprocess.run([*BASE_COMPOSE_CMD, "up", "-d", "--wait"], check=True)
    try:
        yield
    finally:
        subprocess.run([*BASE_COMPOSE_CMD, "down"], check=True)


def dump_data_pg(target=None) -> Path | None:
    target: Path | None = (
        target or PROJECT_DIR / "backups" / f"sqlite_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    )
    target.parent.mkdir(exist_ok=True)
    cmd = [
        *BASE_COMPOSE_CMD,
        "exec",
        "web",
        "uv",
        "run",
        "python",
        "manage.py",
        "dumpdata",
        "trail_status",
        "--indent",
        "2",
    ]
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    target.write_text(res.stdout, encoding="utf-8")
    return target


def load_data_sqlite(filepath: Path):
    cmd = ["uv", "run", "python", "manage.py", "loaddata", str(filepath)]
    subprocess.run(cmd, check=True)


def main():
    dumpfile_path = save_blob()
    code: int = run_pg_restore(filepath=dumpfile_path)
    if code != 0:
        print("cloud_storageからの最新ファイルDL中にエラーが発生しました")
        sys.exit(code)

    with start_container():
        sqlite_data_path = dump_data_pg()
        try:
            load_data_sqlite(sqlite_data_path)
            print("データをsqliteに取り込みました")
        finally:
            sqlite_data_path.unlink(missing_ok=True)
            print("一時ファイル削除しました")


if __name__ == "__main__":
    main()
