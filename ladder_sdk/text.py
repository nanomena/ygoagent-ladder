"""Messages in Chinese, English and Japanese. LADDER_LANG=zh|en|ja decides, else the system locale."""

import locale
import os


def _language():
    chosen = os.environ.get("LADDER_LANG") or os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    try:
        chosen = chosen or locale.getlocale()[0] or ""
    except ValueError:
        pass
    chosen = chosen.lower()
    return "zh" if chosen.startswith(("zh", "chinese")) else "ja" if chosen.startswith("ja") else "en"


LANGUAGE = _language()


def say(zh, en, ja):
    return {"zh": zh, "en": en, "ja": ja}[LANGUAGE]
