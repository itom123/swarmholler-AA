from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from http.cookies import SimpleCookie
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from test_proquest_client import LIBRARY, ProQuestSite

SIGN_IN = b'<!doctype html><title>Sign in</title><form><input type="password" name="password"></form>'


class SiteWithPages(ProQuestSite):
    university = "open"

    def page(self, handler):
        path = handler.path.removeprefix(LIBRARY)
        cookies = SimpleCookie(handler.headers.get("Cookie") or "")
        session = ("Set-Cookie", f"SESSION={self.session}; Path=/; HttpOnly; SameSite=Lax")
        if path == "home.action?test_auth=1":
            handler.send(200, b"<!doctype html><title>Home</title>", "text/html", [session, ("Set-Cookie", f"UNIVERSITY={self.university}; Path=/; HttpOnly; SameSite=Lax")])
        elif "UNIVERSITY" in cookies and cookies["UNIVERSITY"].value == self.university:
            handler.send(200, b"<!doctype html><title>Search</title>", "text/html", [session])
        elif "SESSION" not in cookies:
            handler.send(200, SIGN_IN, "text/html")
        else:
            handler.send(200, b"<!doctype html><title>Search</title>", "text/html")


def run(folder: Path, *command: str, code: int = 0) -> dict:
    env = {**os.environ, "SWARMHOLLER_PROQUEST_DATA": str(folder / "profile")}
    result = subprocess.run([sys.executable, str(ROOT / "proquest_cli.py"), *command, "--json"], env=env, capture_output=True, text=True, encoding="utf-8", timeout=180)
    if result.returncode != code:
        raise AssertionError(f"{command[0]} failed ({result.returncode})\n{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout)


def main() -> int:
    site = SiteWithPages()
    base = f"http://127.0.0.1:{site.server.server_address[1]}{LIBRARY}"
    try:
        with tempfile.TemporaryDirectory(prefix="pq-fixture-") as name:
            folder = Path(name)
            assert run(folder, "login", "--start-url", base + "home.action?test_auth=1", "--wait-seconds", "0")["signed_in"]
            assert run(folder, "status", "--verify")["signed_in"]
            assert [row["access"] for row in run(folder, "search", "--query", "synthetic")["rows"]] == ["download", "read", "download", "read"]
            got = run(folder, "download", "--id", "2001", "--out", str(folder / "book.pdf"))
            assert (folder / "book.pdf").read_bytes() == site.books["2001"]["file"], got
            site.session = "two"
            run(folder, "search", "--query", "synthetic", code=3)
            assert run(folder, "renew")["signed_in"]
            assert run(folder, "search", "--query", "synthetic")["rows"]
            site.session, site.university = "three", "closed"
            run(folder, "renew", code=3)
            print(json.dumps({"result": "PASS", "size": got["size"]}))
    finally:
        site.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
