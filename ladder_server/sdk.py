"""Which versions of the participants' SDK are served."""

import re

from ladder_sdk import __version__ as NEWEST

from .decks import Refused

OLDEST = ""  # raise it when older versions stop working here; "" also serves those before 1.1, which do not tell their version


def version(request):
    text = request.headers.get("X-Ladder-SDK", "")
    return text if re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4}){1,2}", text) else ""


def older(one, than):
    return [int(part) for part in one.split(".") if part] < [int(part) for part in than.split(".") if part]


def refuse_old(request):
    used = version(request)
    if older(used, OLDEST):
        url = f"https://{request.host}/files/sdk.zip"
        raise Refused(f"SDK 太旧（{used or '没有版本号'}），请下载 {NEWEST} 版再上线：{url}",
                      f"this SDK is too old ({used or 'no version'}); get {NEWEST} to go online: {url}",
                      f"SDK が古すぎます（{used or 'バージョン情報なし'}）。{NEWEST} をダウンロードしてから参加してください：{url}")
