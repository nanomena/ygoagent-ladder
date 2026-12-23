"""Look for faults of the installed ladder and tell the administrator when one appears or is over. Run by a timer, so that it
also works when the service itself is down. The admin page shows what the last look found."""

import datetime
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import ssl
import subprocess
import time
import urllib.request

from . import notify

AGAIN = 45  # seconds until a fault is looked at once more; a restart is not a fault
DISK = 0.85
CERTIFICATE = 2 * 86400  # it lives 6 days and is renewed at half of that
BACKUP = 30 * 3600


def _state(unit, question="is-active"):
    return subprocess.run(["systemctl", question, unit], capture_output=True, text=True, timeout=20).stdout.strip()


def certificate_left(host):
    with socket.create_connection((host, 443), 10) as plain, ssl.create_default_context().wrap_socket(plain, server_hostname=host) as secure:
        return ssl.cert_time_to_seconds(secure.getpeercert()["notAfter"]) - time.time()


def partner_wanted(data):
    """Whether the ladder has a sparring partner that is meant to be online. It may run on another machine."""
    try:
        database = sqlite3.connect(f"file:{Path(data) / 'ladder.sqlite3'}?mode=ro", uri=True, timeout=10)
        try:
            return database.execute("SELECT 1 FROM accounts WHERE sparring AND status='active'").fetchone() is not None
        finally:
            database.close()
    except sqlite3.Error:
        return False


def look(data, url, host, running, once):
    """{fault: what to say about it}. running: units that must run; once: units that run now and then."""
    faults = {}
    for unit in running:
        if (state := _state(unit)) != "active" and _state(unit, "is-enabled") != "disabled":  # disabled: somebody turned it off
            faults[unit] = f"服务 {unit} 没有运行（{state or '未知'}）"
    for unit in once:
        if _state(unit) == "failed":
            faults[unit] = f"定时任务 {unit} 上次运行失败"
    try:
        with urllib.request.urlopen(url + "/api/ladders", timeout=15) as response:
            ladders = json.load(response)["ladders"]
        for ladder in ladders if partner_wanted(data) else []:
            if ladder["status"] == "open":
                with urllib.request.urlopen(f"{url}/api/ladders/{ladder['id']}", timeout=15) as response:
                    agents = json.load(response)["agents"]
                if not any(agent["sparring"] and agent["online"] for agent in agents):
                    faults["partner " + ladder["id"]] = f"陪练不在线（{ladder['id']} 天梯）"
    except (OSError, ValueError, KeyError, TypeError) as problem:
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
    files = os.statvfs(data)  # replays are small: a disk can run out of files long before it is full
    if files.f_files and 1 - files.f_favail / files.f_files > DISK:
        faults["files"] = f"磁盘还能再放 {files.f_favail} 个文件，快到上限了"
    backups = [path.stat().st_mtime for path in (Path(data) / "backups").glob("ladder-*.sqlite3")]
    if time.time() - max(backups, default=0) > BACKUP and time.time() - (Path(data) / "account.secret").stat().st_mtime > BACKUP:
        faults["backup"] = "超过一天没有新的数据库备份"
    return faults


def known(data, which="now"):
    """now: what the last look found; told: what the administrator got a message about."""
    try:
        return dict(json.loads((Path(data) / "faults.json").read_text())[which])
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _keep(data, now, told):
    draft = Path(data) / "faults.json.new"
    draft.write_text(json.dumps({"now": now, "told": told}, ensure_ascii=False))
    draft.replace(Path(data) / "faults.json")


def run(data, url, host, running, once, sleep=time.sleep):
    before = known(data, "told")

    def looked():
        """While the pages do not answer, nobody can say whether a partner is online: one that was missing still is."""
        found = look(data, url, host, running, once)
        return found | {name: text for name, text in before.items() if name.startswith("partner ") and "pages" in found}

    faults = looked()
    if set(faults) - set(before):
        sleep(AGAIN)
        again = looked()
        faults = {name: text for name, text in again.items() if name in faults}
    new, over = [name for name in faults if name not in before], [name for name in before if name not in faults]
    lines = ["故障：" + faults[name] for name in new] + ["已恢复：" + before[name] for name in over]
    for line in lines:
        print(line, flush=True)
    _keep(data, faults, before)  # for the admin page, also if the message fails
    robot = notify.address(data)
    if lines and robot:
        notify.send(robot, "\n".join(lines) + f"\n{datetime.datetime.now():%m-%d %H:%M}")  # if it fails, the next look tries again
    _keep(data, faults, faults)
