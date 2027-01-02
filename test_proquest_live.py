from __future__ import annotations

import hashlib
import os
import subprocess
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import proquest_cli
import proquest_live
from proquest_live import Config, ProQuestError, ProQuestLive, normalize_query, normalize_row, validate_doc_id
from test_proquest_client import SignedInTestCase


class ProQuestLiveTests(SignedInTestCase):
    def setUp(self):
        super().setUp()
        self.config = Config(self.root, flags_path=self.root / "flags.json", cache_path=self.root / "cache.db", stage_path=self.root / "stage", data_dir=self.data)
        self.renewed = []
        self.can_renew = False
        self.live = ProQuestLive(self.config, renew=self.renew)

    def renew(self, root):
        self.renewed.append(root)
        if self.can_renew:
            self.site.sign_in(root, "two")
        return self.can_renew

    def refused(self, code, call, *args, **more):
        with self.assertRaises(ProQuestError) as caught:
            call(*args, **more)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_the_login_is_read_where_the_login_command_saves_it(self):
        kept = {name: value for name, value in os.environ.items() if not name.startswith("SWARMHOLLER_PROQUEST_")}
        with patch.dict(os.environ, kept, clear=True):
            self.assertEqual(Config(self.root).data_dir, proquest_cli.data_dir(None))

    def test_the_status_asks_nobody(self):
        self.assertEqual([self.live.status()[name] for name in ("enabled", "downloads_enabled", "available", "signed_in", "library")], [True, True, "ready", True, "example"])
        self.config.data_dir = self.root / "nobody"
        self.assertEqual([self.live.status()[name] for name in ("available", "signed_in", "library")], ["signed_out", False, None])
        self.assertEqual(self.site.asked, [])

    def test_a_switched_off_source_answers_nothing(self):
        self.config.save_flags({"search_enabled": False, "downloads_enabled": False})
        self.refused("disabled", self.live.search, "synthetic")
        self.refused("disabled", self.live.download, "2001", self.root / "got")
        self.assertEqual(self.live.status()["available"], "off")

    def test_a_page_of_results_is_kept_for_a_while(self):
        first = self.live.search("synthetic", client="one")
        self.assertEqual((first["state"], first["page_size"], first["has_more"], first["next_page"]), ("fresh", 20, False, None))
        self.assertEqual([(row["title"], row["access"]) for row in first["rows"]], [("A Synthetic Book: Notes", "download"), ("Only for Readers", "read"), ("A Flowing Book", "download"), ("Closed", "read")])
        self.assertEqual((first["rows"][0]["author"], first["rows"][0]["language"], first["rows"][2]["extension"]), ("Example, Ada; Fixture, Ben", "eng", "epub"))
        asked = len(self.site.asked)
        self.assertEqual(self.live.search("Synthetic", client="one")["state"], "cached")
        self.assertEqual(len(self.site.asked), asked)
        self.assertEqual(self.live.search("synthetic", client="one", refresh=True)["state"], "fresh")

    def test_books_to_download_are_a_list_of_their_own(self):
        self.live.search("synthetic")
        found = self.live.search("synthetic", downloadable=True)
        self.assertEqual((found["state"], [row["doc_id"] for row in found["rows"]]), ("fresh", ["2001", "2003"]))

    def test_saved_results_stand_in_for_a_fault(self):
        self.live.search("synthetic")
        for answer, notice in (((500, b""), "upstream"), ((401, b""), "signed_out")):
            self.site.answer = answer
            stale = self.live.search("synthetic", refresh=True)
            self.assertEqual((stale["state"], stale["notice"], len(stale["rows"])), ("stale", notice, 4))
            self.refused(notice, self.live.search, "other")
        self.assertEqual(self.live.admin_status()["health"]["error"], "signed_out")

    def test_one_member_cannot_ask_without_end(self):
        self.config.save_flags({"per_client_searches_per_minute": 2})
        self.live.search("one", client="a")
        self.live.search("two", client="a")
        self.assertGreater(self.refused("rate_limited", self.live.search, "three", client="a").retry_after, 0)
        self.live.search("three", client="b")

    def test_a_detail_adds_the_pages_and_keeps_what_is_known(self):
        self.live.search("synthetic")
        row = self.live.detail("2001")
        self.assertEqual((row["pages"], row["publisher"], row["access"]), (12, "Example Press", "download"))
        self.assertEqual(self.live.book("2001")["pages"], 12)
        self.assertEqual(self.live.detail("2004")["title"], "Closed")
        self.assertIsNone(self.live.book("999999"))

    def test_a_download_needs_a_known_book_and_a_yes(self):
        self.refused("not_found", self.live.check_download_admission, "2001", confirm=True)
        self.live.search("synthetic")
        self.refused("confirm_required", self.live.check_download_admission, "2001", confirm=False)
        self.live.cache.put_book({"doc_id": "2005", "title": "No access", "access": "none"})
        self.refused("read_only", self.live.check_download_admission, "2005", confirm=True)
        self.assertEqual(self.live.check_download_admission("2002", confirm=True)["doc_id"], "2002")
        self.assertEqual(self.live.check_download_admission("2001", confirm=True)["doc_id"], "2001")

    def test_a_download_has_a_plain_name_and_true_sums(self):
        self.live.search("synthetic")
        for doc_id, name in (("2001", "A Synthetic Book_ Notes - Example, Ada; Fixture, Ben.pdf"), ("2003", "A Flowing Book - Example, Ada; Fixture, Ben.epub")):
            got = self.live.download(doc_id, self.root / "got" / doc_id)
            file = Path(got["path"]).read_bytes()
            self.assertEqual((got["name"], got["size"], got["pages"]), (name, len(file), 12))
            self.assertEqual((got["sha256"], got["md5"]), (hashlib.sha256(file).hexdigest(), hashlib.md5(file).hexdigest()))
            self.assertEqual([path.name for path in Path(got["path"]).parent.iterdir()], [name])

    def test_a_failed_download_makes_room_for_the_next(self):
        self.live.search("synthetic")
        self.refused("cancelled", self.live.download, "2001", self.root / "got", progress_cb=lambda *_: None, should_stop=iter([False, True]).__next__)
        self.assertEqual(self.live.download("2001", self.root / "got")["pages"], 12)
        self.assertEqual([(event["op"], event["exit_class"]) for event in self.live.admin_status()["events"]][:2], [("download", "ok"), ("download", "cancelled")])

    def test_a_read_only_book_is_captured_by_the_reader_tool(self):
        self.live.search("synthetic")
        captured = {}

        def fake(doc_id, target, *, timeout, should_stop=None, progress_cb=None, metadata=None):
            captured["doc"] = doc_id
            captured["metadata"] = metadata
            if progress_cb:
                progress_cb(0, 0)
            Path(target).write_bytes(b"%PDF-1.4\n" + b"0" * 64 + b"\n%%EOF\n")
            return {"pages": 3}

        self.live.capture = fake
        got = self.live.download("2002", self.root / "got")
        file = Path(got["path"]).read_bytes()
        self.assertEqual((got["extension"], got["pages"], got["name"]), ("pdf", 3, "Only for Readers - Example, Ada; Fixture, Ben.pdf"))
        self.assertEqual(got["sha256"], hashlib.sha256(file).hexdigest())
        self.assertEqual(captured["doc"], "2002")
        self.assertEqual(captured["metadata"]["title"], "Only for Readers")

    def test_a_read_only_epub_is_published_as_epub(self):
        import zipfile
        self.live.search("synthetic")

        def fake(doc_id, target, **kwargs):
            with zipfile.ZipFile(target, "w") as book:
                book.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
                book.writestr("META-INF/container.xml", b"<container/>")
                book.writestr("OEBPS/content.opf", b"<package/>")
            return {"pages": 2, "extension": "epub"}

        self.live.capture = fake
        got = self.live.download("2002", self.root / "got")
        self.assertEqual((got["extension"], got["pages"], got["name"]), ("epub", 2, "Only for Readers - Example, Ada; Fixture, Ben.epub"))
        self.assertTrue(Path(got["path"]).read_bytes().startswith(b"PK"))

    def test_the_admin_check_asks_the_site(self):
        self.assertIsNone(self.live.admin_check()["health"]["error"])
        self.site.session = "two"
        checked = self.live.admin_check()
        self.assertEqual((checked["health"]["error"], checked["events"][0]["op"]), ("signed_out", "check"))

    def test_an_ended_session_is_renewed_once_for_all_who_wait(self):
        self.live.search("synthetic")
        self.can_renew, self.site.session, states = True, "two", []
        asking = [threading.Thread(target=lambda n=n: states.append(self.live.search(f"book {n}")["state"])) for n in range(5)]
        for one in asking:
            one.start()
        for one in asking:
            one.join(20)
        self.assertEqual((states, self.renewed), (["fresh"] * 5, [self.data]))
        self.assertEqual(self.live.download("2001", self.root / "got")["pages"], 12)
        self.assertIsNone(self.live.admin_check()["health"]["error"])

    def test_a_download_renews_an_ended_session_too(self):
        self.live.search("synthetic")
        self.can_renew, self.site.session = True, "two"
        self.assertEqual(self.live.download("2001", self.root / "got")["pages"], 12)

    def test_a_refused_renewal_is_not_repeated_at_once(self):
        self.site.session = "two"
        for query in ("one", "two"):
            self.refused("signed_out", self.live.search, query)
        self.assertEqual(len(self.renewed), 1)
        with patch.object(proquest_live.time, "monotonic", return_value=self.live._renew_after + 1):
            self.refused("signed_out", self.live.search, "three")
        self.assertEqual(len(self.renewed), 2)
        self.site.sign_in(self.data, "two")
        self.assertEqual(self.live.search("four")["state"], "fresh")

    def test_without_a_login_and_for_other_faults_nothing_is_renewed(self):
        self.site.answer = (500, b"")
        self.refused("upstream", self.live.search, "synthetic")
        self.config.data_dir = self.root / "nobody"
        self.refused("signed_out", self.live.search, "synthetic")
        self.assertEqual(self.renewed, [])

    def test_the_command_line_accepts_the_renewal(self):
        done = subprocess.run(proquest_live.renewal(self.root / "nobody"), capture_output=True, timeout=60)
        self.assertEqual(done.returncode, proquest_cli.EXIT_CODES["signed_out"], done.stderr)
        self.assertFalse(proquest_live.renew_login(self.root / "nobody"))

    def test_titles_are_plain(self):
        for raw, title in (("Library: : Approaches", "Library: Approaches"), ("A : B ; C", "A: B; C"), ("Re:Vision 3:2", "Re:Vision 3:2"), ("\u666e \u5929 : \u300a \u7261 \u4e39 \u300b A", "\u666e\u5929: \u300a\u7261\u4e39\u300b A"), ("\uac00 \ub098", "\uac00 \ub098")):
            self.assertEqual(normalize_row({"doc_id": "1", "title": raw})["title"], title)

    def test_validation(self):
        self.assertRaises(ValueError, normalize_query, "   ")
        self.refused("invalid_id", validate_doc_id, "../6234902")
        self.assertIsNone(normalize_row({"doc_id": "x"}))


if __name__ == "__main__":
    unittest.main()
