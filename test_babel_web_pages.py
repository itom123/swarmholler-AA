from __future__ import annotations

import base64
import json
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import test_babel_vault as vault_tests
from test_babel_vault import ADMIN, MEMBER, OTHER, pdf

sys.path.append(str(Path(__file__).resolve().parent / "babel"))
import web_pages  # noqa: E402

ADDRESS = "https://museum.example/shows/lanterns"
FIRST = "The painter builds her lanterns from the plans of ferries that were never launched, and hangs them in the order of their numbers."
SECOND = "In the last room, a film of eleven minutes follows a courier who delivers the same lamp twice, to two doors that are one door."
MENU = "".join(f'<li><a href="/{name}">{name}</a></li>' for name in ("Visit", "Tickets", "Shop", "Press"))


def html(head="", body="", language="en"):
    return f"""<!doctype html><html lang="{language}-GB"><head><meta charset="utf-8"><title>Lanterns | The Harbour Museum</title><meta property="og:site_name" content="The Harbour Museum">{head}</head><body>
<header><nav><ul>{MENU}</ul></nav></header><main><h1>Lanterns</h1><p>{FIRST}</p><script>alert("x")</script><h2>The last room</h2><div>{SECOND} <a href="/film">A film</a> of light.</div><div>{FIRST.upper()}</div><p>{SECOND[::-1]}</p>{body}</main>
<div aria-hidden="true">Hidden words of a menu that nobody reads</div><footer>All rights reserved by the museum and its friends</footer></body></html>""".encode()


class Reading(unittest.TestCase):
    def test_the_text_is_read_without_menus_and_scripts(self):
        found = web_pages.read(html(body="<time>2026-02-03T10:00:00</time><ul><li>One lamp of brass</li></ul><blockquote>A lamp is a promise.</blockquote>"), ADDRESS)
        self.assertEqual((found.title, found.site, found.language, found.date, found.authors), ("Lanterns", "The Harbour Museum", "en", "", []))
        self.assertEqual(found.blocks[:3], [("p", FIRST), ("h2", "The last room"), ("p", SECOND + " A film of light.")])
        self.assertEqual(found.blocks[-2:], [("li", "One lamp of brass"), ("blockquote", "A lamp is a promise.")])
        said = " ".join(text for _, text in found.blocks)
        for word in ("Tickets", "alert", "Hidden", "rights", "2026-02"):
            self.assertNotIn(word, said)

    def test_the_details_come_from_the_page(self):
        told = {"@graph": [{"@type": "NewsArticle", "headline": "Lanterns, again", "author": [{"name": "Leila Haddad"}, {"name": "The Harbour Museum"}, "https://museum.example/who"], "datePublished": "2026-03-04T08:00:00Z"}]}
        found = web_pages.read(html(f'<script type="application/ld+json">{json.dumps(told)}</script><script type="application/ld+json">{{broken</script>'), ADDRESS)
        self.assertEqual((found.title, found.authors, found.date), ("Lanterns, again", ["Leila Haddad"], "2026-03-04"))
        found = web_pages.read(html('<meta name="citation_title" content="On Lamps"><meta name="citation_author" content="Haddad, Leila"><meta name="citation_author" content="Ellery, Rowan"><meta name="citation_date" content="1987">'), ADDRESS)
        self.assertEqual((found.title, found.authors, found.date), ("On Lamps", ["Haddad, Leila", "Ellery, Rowan"], "1987"))

    def test_a_page_for_paying_readers_or_without_text_is_refused(self):
        for data, reason in ((html('<script type="application/ld+json">{"@type": "Article", "isAccessibleForFree": "False"}</script>'), "paid"), (b"<html><body><div id=app></div></body></html>", "empty"), (b"", "empty"), (b"\x00\xff" * 900, "empty")):
            with self.assertRaises(web_pages.Refused) as told:
                web_pages.read(data, ADDRESS)
            self.assertEqual(told.exception.reason, reason)

    def test_deep_and_odd_pages_do_no_harm(self):
        deep = b"<html><body>" + b"<div>" * 3000 + FIRST.encode() * 5 + b"</div>" * 3000
        try:
            web_pages.read(deep, ADDRESS)
        except web_pages.Refused:
            pass
        found = web_pages.read(html(body="<p>&lt;script&gt;alert(1)&lt;/script&gt; \x01 stands here as words of the page and as nothing else.</p>"), ADDRESS)
        body, _ = web_pages.body_of(found, 'https://museum.example/"><script>', "2 January 2027")
        self.assertNotIn("<script", body)
        self.assertNotIn("\x01", body)


class Keeping(vault_tests.VaultTests):
    def setUp(self):
        super().setUp()
        self.data, self.last, self.asked = html('<meta name="date" content="2026-03-04">'), ADDRESS, []
        self.enterContext(patch.object(self.mod.web_pages.beyond, "ask_service", self.service))

    def service(self, _context, _user, path, asked):
        self.asked.append((path, asked))
        answer = {"refused": self.data} if isinstance(self.data, str) else {"address": self.last, "data": base64.b64encode(self.data).decode()}
        return 200, answer, None

    def keep(self, address=ADDRESS, uid=MEMBER, name=""):
        user = self.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        try:
            return self.mod.web_pages.keep(self.mod.HERE, self.conn, user, address, name)
        finally:
            self.conn.commit()

    def item(self, name):
        return self.conn.execute("SELECT i.*, f.storage_key, f.extension, f.original_filename FROM items i JOIN item_files f ON f.item_id=i.id WHERE i.id=?", (name,)).fetchone()

    def test_a_page_becomes_a_private_article_with_its_source(self):
        name, is_new = self.keep()
        row = self.item(name)
        self.assertTrue(is_new)
        self.assertEqual((row["kind"], row["title"], row["publisher"], row["year"], row["language"], row["visibility"], row["metadata_state"], row["original_filename"]), ("journal", "Lanterns", "The Harbour Museum", 2026, "en", "private", "ready", "Lanterns.epub"))
        mark = json.loads(row["extra"])["web_page"]
        self.assertEqual((mark["address"], mark["date"]), (ADDRESS, "2026-03-04"))
        with zipfile.ZipFile(self.mod.resolve_storage_path(row["storage_key"])) as book:
            text = book.read("book/page.xhtml").decode()
        self.assertIn(f"<p>{FIRST}</p>", text)
        self.assertIn(f'<a href="{ADDRESS}">The Harbour Museum</a>', text)
        self.assertEqual(self.asked, [("page", {"address": ADDRESS})])

    def test_the_same_page_is_kept_once_for_each_member(self):
        name, _ = self.keep()
        self.assertEqual(self.keep(), (name, False))
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.keep("https://museum.example/old"), (name, False))
        self.assertNotEqual(self.keep(uid=OTHER)[0], name)

    def test_a_page_never_becomes_public(self):
        name, _ = self.keep()
        status, answer = self.req("PATCH", f"/items/{name}", MEMBER, {"visibility": "public"})
        self.assertEqual((status, answer["error"]["code"]), (409, "web_page"))
        self.assertEqual(self.req("POST", f"/admin/items/{name}/moderate", ADMIN, {"action": "restore_public"})[0], 409)
        self.conn.execute("UPDATE items SET visibility='public'")
        self.assertEqual(self.item(name)["visibility"], "private")
        self.conn.rollback()

    def test_a_pdf_is_kept_as_it_is(self):
        self.data, self.last = pdf("wall texts"), "https://museum.example/files/Wall_Texts-2026.pdf"
        row = self.item(self.keep()[0])
        self.assertEqual((row["extension"], row["title"], row["publisher"], row["visibility"]), ("pdf", "Wall Texts 2026", "museum.example", "private"))
        self.last = "https://museum.example/files/08.pdf"
        self.data = pdf("more wall texts")
        self.assertEqual(self.item(self.keep(self.last, name="Words on the walls")[0])["title"], "Words on the walls")

    def test_a_refusal_keeps_nothing_and_says_why(self):
        for data, reason in (("robots", "robots"), ("something new", "something new"), (b"<p>short</p>", "empty")):
            self.data = data
            with self.assertRaises(self.mod.web_pages.Refused) as told:
                self.keep()
            self.assertEqual(told.exception.reason, reason)
            self.assertTrue(told.exception.text.endswith("."))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM items WHERE json_extract(extra,'$.web_page.address') IS NOT NULL").fetchone()[0], 0)

    def test_a_day_has_twenty_pages(self):
        with patch.object(self.mod.web_pages, "A_DAY", 1):
            self.keep()
            self.last = "https://museum.example/two"
            with self.assertRaises(self.mod.web_pages.Refused) as told:
                self.keep("https://museum.example/two")
        self.assertEqual(told.exception.reason, "enough")


for inherited in [name for name in dir(vault_tests.VaultTests) if name.startswith("test_") and name not in vars(Keeping)]:
    setattr(Keeping, inherited, None)


if __name__ == "__main__":
    unittest.main()
