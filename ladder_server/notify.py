"""Messages to the administrator, through the robot of a chat group: Feishu, WeCom, DingTalk, or any address that takes {"text": ...}."""

import json
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from .decks import Refused

TITLE = "Agent 天梯"  # every message starts with it: some robots only take messages with a word agreed on


def _file(data):
    return Path(data) / "notify.json"


def address(data):
    try:
        return json.loads(_file(data).read_text())["url"]
    except FileNotFoundError:
        return None


def set_address(data, url):
    path = _file(data)
    if url is None:
        path.unlink(missing_ok=True)
        return
    path.touch(mode=0o600)  # who has the address can write to the group
    path.write_text(json.dumps({"url": url}))


def host(url):
    return urllib.parse.urlsplit(url).hostname or ""


def send(url, text):
    """Raises Refused if the robot did not take the message."""
    text, name = f"{TITLE}：{text}", host(url)
    if not url.startswith("https://") or not name:
        raise Refused("地址要以 https:// 开头", "the address must start with https://", "アドレスは https:// で始めてください")
    if name.endswith((".feishu.cn", ".larksuite.com")):
        body = {"msg_type": "text", "content": {"text": text}}
    elif name in ("qyapi.weixin.qq.com", "oapi.dingtalk.com"):
        body = {"msgtype": "text", "text": {"content": text}}
    else:
        body = {"text": text}
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "User-Agent": "agent-ladder"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            answer = response.read(4096)
    except (OSError, ValueError) as problem:  # without the address: it is a secret
        reason = f"HTTP {problem.code}" if isinstance(problem, urllib.error.HTTPError) else type(problem).__name__
        raise Refused(f"消息没有发出去：{reason}", f"the message was not sent: {reason}", f"メッセージを送れませんでした：{reason}") from None
    try:
        answer = json.loads(answer)
    except ValueError:
        return
    if isinstance(answer, dict) and answer.get("errcode", answer.get("code", 0)) not in (0, None):  # these robots refuse with HTTP 200
        reason = str(answer.get("errmsg") or answer.get("msg") or answer)[:200]
        raise Refused(f"机器人没有接受消息：{reason}", f"the robot refused the message: {reason}", f"ボットがメッセージを受け付けませんでした：{reason}")
