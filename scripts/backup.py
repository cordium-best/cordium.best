#!/usr/bin/env python3
"""Private online SQLite/config backup. Run as the deployment owner on Debian."""

import datetime, fcntl, hashlib, json, os, pathlib, re, shutil, sqlite3, subprocess, tarfile, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEST = pathlib.Path.home() / "cordium-backup" / "scheduled"
os.umask(0o077)
DEST.mkdir(parents=True, exist_ok=True, mode=0o700)
lock = open(DEST / ".backup.lock", "a")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit("Backup already running")
state = DEST / "status.json"


def status(value):
    temp = state.with_suffix(".tmp")
    temp.write_text(json.dumps(value) + "\n")
    temp.replace(state)


# The consistent copy lives temporarily on the data volume, not RAM or the /tmp tmpfs.
# Stream in chunks so large project databases do not have to fit in process memory.
program = """import os,sqlite3,sys,tempfile
source=os.environ.get('DATABASE','/data/cordium.sqlite3')
fd,target=tempfile.mkstemp(prefix='.cordium-snapshot-',suffix='.sqlite3',dir=os.path.dirname(source));os.close(fd)
try:
 with sqlite3.connect(source,timeout=30) as src,sqlite3.connect(target) as dst:src.backup(dst,pages=256,sleep=0.05)
 with open(target,'rb') as data:
  while chunk:=data.read(1024*1024):sys.stdout.buffer.write(chunk)
finally:os.unlink(target)
"""
try:
    # Compose exec can select a one-off staging container sharing the service label.
    # Resolve only the non-one-off production container, and fail closed on ambiguity.
    config = json.loads(
        subprocess.check_output(
            ["docker", "compose", "config", "--format", "json"], cwd=ROOT, text=True
        )
    )
    containers = subprocess.check_output(
        [
            "docker",
            "ps",
            "--filter",
            "label=com.docker.compose.project=" + config["name"],
            "--filter",
            "label=com.docker.compose.service=app",
            "--filter",
            "label=com.docker.compose.oneoff=False",
            "--format",
            "{{.ID}}",
        ],
        text=True,
    ).split()
    if len(containers) != 1:
        raise RuntimeError("Expected exactly one production app container")
    production = containers[0]
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    final = DEST / ("cordium-" + stamp + ".tar.gz")
    if final.exists():
        raise RuntimeError("Backup timestamp already exists")
    with tempfile.TemporaryDirectory(prefix=".incomplete-", dir=DEST) as work:
        work = pathlib.Path(work)
        snapshot = work / "cordium.sqlite3"
        # Allow room for the online copy and compressed archive on this same filesystem.
        raw = subprocess.check_output(
            [
                "docker",
                "exec",
                production,
                "python",
                "-c",
                "import os;print(os.path.getsize(os.environ.get('DATABASE','/data/cordium.sqlite3')))",
            ],
            cwd=ROOT,
            text=True,
        )
        if shutil.disk_usage(DEST).free < int(raw) * 3 + 256 * 1048576:
            raise RuntimeError("Not enough free disk space for a safe backup")
        with snapshot.open("wb") as output:
            subprocess.run(
                ["docker", "exec", production, "python", "-c", program],
                cwd=ROOT,
                stdout=output,
                check=True,
                timeout=1800,
            )
        with sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True) as c:
            if c.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("Snapshot failed SQLite integrity check")
            projects = c.execute("SELECT count(*) FROM projects").fetchone()[0]
            missing = c.execute(
                "SELECT count(*) FROM projects p LEFT JOIN project_ids r ON r.id=p.id WHERE r.id IS NULL"
            ).fetchone()[0]
            if missing:
                raise RuntimeError("Snapshot is missing permanent ID reservations")
        digest = hashlib.file_digest(snapshot.open("rb"), "sha256").hexdigest()
        manifest = work / "manifest.json"
        manifest.write_text(
            json.dumps(
                {
                    "created_utc": stamp,
                    "database_sha256": digest,
                    "projects": projects,
                    "format": 1,
                }
            )
            + "\n"
        )
        archive = work / "backup.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(snapshot, arcname="cordium.sqlite3")
            tar.add(manifest, arcname="manifest.json")
            for name in (
                ".env",
                ".dockerignore",
                "README.md",
                "SECURITY.md",
                "tests",
                "package.json",
                "package-lock.json",
                "app.py",
                "service_limits.py",
                "publishing_control.py",
                "admin_routes.py",
                "mcp_routes.py",
                "publication_queue.py",
                "worker.py",
                "observability.py",
                "analytics.py",
                "api_contract.py",
                "cache_invalidation.py",
                "requirements.txt",
                "Dockerfile",
                "compose.yaml",
                "static",
                "templates",
                "scripts",
                "cloudflared/runtime",
                "credentials",
            ):
                path = ROOT / name
                if path.exists():
                    tar.add(path, arcname="deployment/" + name)
        archive.replace(final)
    checksum = hashlib.file_digest(final.open("rb"), "sha256").hexdigest()
    final.with_suffix(final.suffix + ".sha256").write_text(
        checksum + "  " + final.name + "\n"
    )
    status(
        {
            "ok": True,
            "last_success": int(time.time()),
            "archive": final.name,
            "bytes": final.stat().st_size,
            "projects": projects,
        }
    )
    # Keep every hourly backup for 48h, one per UTC day for 30d. Never prune manual backups.
    seen = set()
    now = time.time()
    for path in sorted(DEST.glob("cordium-*.tar.gz"), reverse=True):
        if not re.fullmatch(r"cordium-\d{8}T\d{6}Z\.tar\.gz", path.name):
            continue
        age = now - path.stat().st_mtime
        day = path.name[8:16]
        keep = age < 48 * 3600 or age < 30 * 86400 and day not in seen
        seen.add(day)
        if not keep:
            path.unlink()
            path.with_suffix(path.suffix + ".sha256").unlink(missing_ok=True)
    print("Backup complete:", final.name, "projects:", projects)
except Exception as error:
    previous = json.loads(state.read_text()) if state.exists() else {}
    status(
        {**previous, "ok": False, "last_failure": int(time.time()), "error": str(error)}
    )
    raise
