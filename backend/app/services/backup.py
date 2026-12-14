"""Database backups with retention. SQLite uses the online backup API; PostgreSQL uses pg_dump."""
from __future__ import annotations

import gzip
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta
from urllib.parse import urlparse

from ..config import get_settings


def backup_database() -> str:
    s = get_settings()
    folder = s.data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    url = s.database_url
    if url.startswith("sqlite"):
        src_path = url.split("///", 1)[1]
        dest = folder / f"oakcraft-seo-{stamp}.db"
        src = sqlite3.connect(src_path)
        dst = sqlite3.connect(dest)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        out = dest
    elif url.startswith("postgresql"):
        if not shutil.which("pg_dump"):
            return "pg_dump not found on the worker — use your database host's managed backups (see docs/DEPLOYMENT.md)."
        u = urlparse(url.replace("postgresql+psycopg", "postgresql"))
        env = {**os.environ, "PGPASSWORD": u.password or ""}
        out = folder / f"oakcraft-seo-{stamp}.sql.gz"
        cmd = ["pg_dump", "--no-owner", "-h", u.hostname or "localhost", "-p", str(u.port or 5432), "-U", u.username or "",
               (u.path or "/").lstrip("/")]
        proc = subprocess.run(cmd, env=env, capture_output=True, timeout=1800)
        if proc.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {proc.stderr.decode()[:500]}")
        with gzip.open(out, "wb") as f:
            f.write(proc.stdout)
    else:
        return "Unsupported database for file backups."
    cutoff = datetime.utcnow() - timedelta(days=s.backup_retention_days)
    removed = 0
    for f in folder.glob("oakcraft-seo-*"):
        if datetime.utcfromtimestamp(f.stat().st_mtime) < cutoff:
            f.unlink()
            removed += 1
    return f"Backup written: {out.name} ({out.stat().st_size // 1024} KB); {removed} old backup(s) removed."


def list_backups() -> list[dict]:
    folder = get_settings().data_dir / "backups"
    return [{"name": f.name, "size_kb": f.stat().st_size // 1024,
             "created": datetime.utcfromtimestamp(f.stat().st_mtime).isoformat() + "Z"}
            for f in sorted(folder.glob("oakcraft-seo-*"), reverse=True)]
