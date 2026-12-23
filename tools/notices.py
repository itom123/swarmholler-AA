#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_sync as base

APP_ID = "Swarmholler"
TEXT_CHARS = 400
LINK = re.compile(r"https://github\.com/[\w./#-]+")
SHOW = """$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime]
$content = [Windows.Data.Xml.Dom.XmlDocument]::new()
$content.LoadXml($env:SWARMHOLLER_NOTICE)
$notice = [Windows.UI.Notifications.ToastNotification]::new($content)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:SWARMHOLLER_NOTICE_APP).Show($notice)
Start-Sleep -Seconds 1"""


def toast(text: str) -> str:
    title, _, body = text.partition("\n")
    link = LINK.search(body)
    opening = '<action content="Open" activationType="protocol" arguments=%s/>' % quoteattr(link.group()) if link else ""
    return (
        '<toast scenario="reminder"><visual><binding template="ToastGeneric"><text>%s</text><text>%s</text></binding></visual>'
        '<actions>%s<action content="Close" activationType="system" arguments="dismiss"/></actions></toast>'
    ) % (escape(title), escape(body[:TEXT_CHARS]), opening)


def register_name() -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AppUserModelId" + "\\" + APP_ID) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_ID)


def show(text: str) -> None:
    register_name()
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SHOW],
        env={**os.environ, "SWARMHOLLER_NOTICE": toast(text), "SWARMHOLLER_NOTICE_APP": APP_ID},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def show_waiting() -> int:
    failed = 0
    for path in sorted((base.STATE_DIR / "notices").glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            show(json.loads(path.read_text(encoding="utf-8"))["text"])
            path.unlink()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            failed += 1
            base.log("ERROR: a notice was not shown: %s" % type(exc).__name__)
    return int(failed > 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show the waiting notices of the Swarmholler automation to the signed-in user")
    parser.add_argument("--test", action="store_true", help="show a test notice")
    args = parser.parse_args(argv)
    if args.test:
        base.alert("test", "Swarmholler notices work\nA notice like this one tells you when the automation needs you. It stays until you close it.")
    return show_waiting()


if __name__ == "__main__":
    raise SystemExit(main())
