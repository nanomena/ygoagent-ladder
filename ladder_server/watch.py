"""Look for faults of the installed ladder and tell the administrator when one appears or is over. Run by a timer, so that it
also works when the service itself is down. The admin page shows what the last look found."""

import datetime
import json
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import time
import urllib.request

from . import notify

AGAIN = 45  # seconds until a fault is looked at once more; a restart is not a fault
DISK = 0.85
CERTIFICATE = 2 * 86400  # it lives 6 days and is renewed at half of that
BACKUP = 30 * 3600


def _state(unit):
    return subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, timeout=20).stdout.strip()


def certificate_left(host):
    with socket.create_connection((host, 443), 10) as plain, ssl.create_default_context().wrap_socket(plain, server_hostname=host) as secure:
        return ssl.cert_time_to_seconds(secure.getpeercert()["notAfter"]) - time.time()


def look(data, url, host, running, once):
    """{fault: what to say about it}. running: units that must run; once: units that run now and then."""
    faults = {}
    for unit in running:
        if (state := _state(unit)) != "active":
            faults[unit] = f"服务 {unit} 没有运行（{state or '未知'}）"
    for unit in once:
        if _state(unit) == "failed":
            faults[unit] = f"定时任务 {unit} 上次运行失败"
    try:
        with urllib.request.urlopen(url + "/api/ladders", timeout=15) as response:
            json.load(response)
    except (OSError, ValueError) as problem:
        faults["pages"] = f"网页接口没有响应（{type(problem).__name__}）"
    if host:
        try:
            left = certificate_left(host)
            if left < CERTIFICATE:
                faults["certificate"] = f"证书还有 {max(0, left) / 3600:.0f} 小时到期，没有自动续上"
        except (OSError, ValueError) as problem:
            faults["certificate"] = f"网站的 HTTPS 打不开（{type(problem).__name__}）"
    disk = shutil.disk_usage(data)
    if disk.used / (disk.used + disk.free) > DISK:
        faults["disk"] = f"磁盘只剩 {disk.free / 2**30:.1f} GB"
    backups = [path.stat().st_mtime for path in (Path(data) / "backups").glob("ladder-*.sqlite3")]
    if time.time() - max(backups, default=0) > BACKUP and time.time() - (Path(data) / "account.secret").stat().st_mtime > BACKUP:
        faults["backup"] = "超过一天没有新的数据库备份"
    return faults


def known(data):
    try:
        return json.loads((Path(data) / "faults.json").read_text())
    except (FileNotFoundError, ValueError):
        return {}


def run(data, url, host, running, once, sleep=time.sleep):
    faults, before = look(data, url, host, running, once), known(data)
    if set(faults) - set(before):
        sleep(AGAIN)
        again = look(data, url, host, running, once)
        faults = {name: text for name, text in again.items() if name in faults}
    new, over = [name for name in faults if name not in before], [name for name in before if name not in faults]
    lines = ["故障：" + faults[name] for name in new] + ["已恢复：" + before[name] for name in over]
    for line in lines:
        print(line, flush=True)
    robot = notify.address(data)
    if lines and robot:
        notify.send(robot, "\n".join(lines) + f"\n{datetime.datetime.now():%m-%d %H:%M}")  # if it fails, the next look tries again
    if lines or not (Path(data) / "faults.json").exists():
        (Path(data) / "faults.json").write_text(json.dumps(faults, ensure_ascii=False))
