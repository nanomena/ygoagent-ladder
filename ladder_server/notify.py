"""Messages to the administrator, through the robot of a chat group: Feishu, WeCom, DingTalk, or any address that takes {"text": ...}."""

import http.client
import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from .decks import Refused

TITLE = "Agent 天梯"  # every message starts with it: some robots only take messages with a word agreed on


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # a robot answers itself; the message goes nowhere else


OPENER = urllib.request.build_opener(_Stay)


def plain(name):
    """A name somebody else chose, so that no group reads a mention, a tag or a link in it."""
    return name.translate(str.maketrans("<>@&/:.", "＜＞＠＆／：．"))


def _file(data):
    return Path(data) / "notify.json"


def address(data):
    try:
        return json.loads(_file(data).read_text())["url"]
    except (OSError, ValueError, KeyError, TypeError):  # none, or not readable: the administrator sets it again
        return None


def set_address(data, url):
    path = _file(data)
    if url is None:
        path.unlink(missing_ok=True)
        return
    draft = path.with_suffix(".new")
    draft.unlink(missing_ok=True)
    with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:  # who has the address can write to the group
        json.dump({"url": url}, out)
    draft.replace(path)


def host(url):
    return urllib.parse.urlsplit(url).hostname or ""


def send(url, text):
    """Raises Refused if the robot did not take the message."""
    text = f"{TITLE}：{text}"
    try:
        name = host(url)
    except ValueError:
        name = ""
    if not url.startswith("https://") or not name:
        raise Refused("地址要以 https:// 开头", "the address must start with https://", "アドレスは https:// で始めてください")
    if name.endswith((".feishu.cn", ".larksuite.com")):
        body = {"msg_type": "text", "content": {"text": text}}
    elif name in ("qyapi.weixin.qq.com", "oapi.dingtalk.com"):
        body = {"msgtype": "text", "text": {"content": text}}
    else:
        body = {"text": text}
    try:
        request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "User-Agent": "agent-ladder"})
        with OPENER.open(request, timeout=15) as response:
            answer = response.read(4096)
    except (OSError, ValueError, http.client.HTTPException) as problem:  # without the address: it is a secret
        reason = f"HTTP {problem.code}" if isinstance(problem, urllib.error.HTTPError) else type(problem).__name__
        raise Refused(f"消息没有发出去：{reason}", f"the message was not sent: {reason}", f"メッセージを送れませんでした：{reason}") from None
    try:
        answer = json.loads(answer)
    except ValueError:
        return
    if isinstance(answer, dict) and answer.get("errcode", answer.get("code", 0)) not in (0, None):  # these robots refuse with HTTP 200
        reason = str(answer.get("errmsg") or answer.get("msg") or answer)[:200]
        raise Refused(f"机器人没有接受消息：{reason}", f"the robot refused the message: {reason}", f"ボットがメッセージを受け付けませんでした：{reason}")
