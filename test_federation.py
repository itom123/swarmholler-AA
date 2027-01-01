import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import actions
import archive_map
import byteoffset_index
import federation
import releases
import scimag
import scry_lines
import scry_lookup


class Routing(unittest.TestCase):
    def test_interleaves_and_groups_exact_hashes(self):
        a = {"md5": "a", "source_id": 42}
        b = {"md5": "b", "source_id": 43}
        other = {"source_id": "iacr:2025/011"}
        self.assertEqual(
            list(federation.merge([[a, b], [other, dict(a)]])), [a, other, b]
        )

    def test_catalog_routing(self):
        with patch.object(scry_lookup, "lookup", return_value=[]) as request:
            federation.remote("category theory", "", "", 10)
            self.assertEqual(
                {x.args[4] for x in request.call_args_list},
                {"journals", "files", "metadata"},
            )
            request.reset_mock()
            federation.remote("10.1145/359340.359342", "", "", 10)
            self.assertEqual(request.call_count, 1)
            self.assertEqual(request.call_args.args[4], "journals")

    def test_an_isbn_is_not_looked_for_in_journals(self):
        with patch.object(scry_lookup, "lookup", return_value=[]) as request:
            federation.remote("0262033844", "", "", 10)
        self.assertEqual({x.args[4] for x in request.call_args_list}, {"files", "metadata"})

    def remote_hit(self, number, title, author="", family="files", closeness=3):
        return {"source_id": "Scry", "record_id": str(number), "title": title, "author": author, "year": 2001, "family": family, "has_file": family == "files", "closeness": closeness}

    def test_remote_files_come_first_and_library_cards_come_once(self):
        found = {
            "files": [self.remote_hit(1, "Glass Towns"), self.remote_hit(2, "Elsewhere", closeness=1)],
            "journals": [],
            "metadata": [
                self.remote_hit(3, "Ada Maker: Glass Towns", closeness=7, family="metadata"),
                self.remote_hit(4, "Glass towns.", "Maker, Ada", family="metadata"),
                self.remote_hit(5, "Glass Towns", "Ada Maker", family="metadata"),
            ],
        }
        with patch.object(scry_lookup, "lookup", side_effect=lambda *a: found[a[4]]):
            rows = federation.remote("Ada Maker Glass Towns", "", "", 10)
        self.assertEqual([hit["record_id"] for hit in rows], ["1", "3", "5", "2"])

    def test_a_row_gets_the_size_that_this_computer_knows(self):
        rows = [
            {"md5": "listed", "btih": "a"},
            {"md5": "packed", "btih": "a"},
            {"md5": "unknown", "btih": "a"},
            {"md5": "listed", "btih": "a", "filesize": 7},
            {"md5": "listed", "btih": "a", "filesize_reported": 8},
            {"title": "A card without a file"},
            {"doi": "10.1/one"},
        ]
        with (
            patch.object(archive_map, "size", side_effect={"listed": 100}.get),
            patch.object(byteoffset_index, "size", side_effect={"packed": 200}.get),
            patch.object(archive_map, "release_meta", return_value=None),
            patch.object(federation.aa_dois, "contains", return_value=False),
            patch.object(scimag, "lookup", return_value=[{"md5": "b", "filesize": 300}]),
        ):
            federation.enrich(rows, None)
        self.assertEqual([row.get("filesize") for row in rows], [100, 200, None, 7, None, None, 300])

    def ordered(self, *books, asked=()):
        rows = [self.remote_hit(number, title, author) for number, (title, author) in enumerate(books)]
        return [hit["title"] for hit in federation.closest(rows, asked)]

    def test_the_book_comes_before_its_solutions(self):
        book, late = ("Tides and Harbours, Third Edition", "Ada Maker"), ("Tides and Harbours: A Long Second Title", "Maker, Ada")
        for companion in [
            ("Tides and harbours [solutions]", "Ada Maker"),
            ("Answers to Tides and Harbours", "A. Maker"),
            ("Manual to Maker's Tides and Harbours", "Otto Helper"),
        ]:
            with self.subTest(companion[0]):
                self.assertEqual(self.ordered(companion, book, late), [book[0], late[0], companion[0]])
        self.assertEqual(self.ordered(("潮汐学习题解答", "王海"), ("潮汐学（第三版）上册", "王海")), ["潮汐学（第三版）上册", "潮汐学习题解答"])

    def test_solutions_come_first_if_they_are_asked_for(self):
        books = ("Tides [solutions]", "Ada Maker"), ("Tides, Third Edition", "Ada Maker")
        self.assertEqual(self.ordered(*books, asked=["tides", "solutions"])[0], "Tides [solutions]")
        manual = ("Solutions Manual for Tides", "Otto Helper, Ada Maker")
        self.assertEqual(self.ordered(manual, ("Tides and Other Seas, with Solutions", "Ada Maker"), ("Tides", "Ada Maker"), asked=["tides", "solutions"])[1], manual[0])
        most = [("Tides: Solutions", "Ada Maker"), ("Tides Solutions", "Ada Maker"), ("Tides, a Book by Itself", "Ada Maker")]
        self.assertEqual(self.ordered(*most)[-1], "Tides, a Book by Itself")

    def test_a_book_with_such_a_word_in_its_own_name_keeps_its_place(self):
        books = ("The Salt Solution", "Ada Maker"), ("The Harbour at Night", "Ada Maker"), ("Salt, a Short History", "Otto Helper")
        self.assertEqual(self.ordered(*books), [title for title, _ in books])

    def deeper(self, here, q="glass", lines=(), **found):
        found = {"files": [], "journals": [], "metadata": [], **found}

        def lookup(q, title, author, limit, family, kind, spent):
            spent.append(5)
            return [dict(hit) for hit in found[family]]

        def enrich(rows, _search):
            for row in rows:
                if row.get("md5", "").startswith("mapped"):
                    row["btih"] = "a" * 40

        with (
            patch.object(scry_lookup, "lookup", side_effect=lookup),
            patch.object(federation, "local", side_effect=here if isinstance(here, Exception) else None, return_value=here),
            patch.object(federation, "enrich", side_effect=enrich),
            patch.object(scry_lines, "quotes", **({"side_effect": lines} if isinstance(lines, Exception) else {"return_value": (list(lines), 7)})),
        ):
            rows, cost = federation.deeper(None, q, "", "")
        return [row["record_id"] for row in rows], cost

    def test_the_deep_index_gives_only_what_is_new_and_can_be_had(self):
        files = [{**self.remote_hit(n, "Glass"), "md5": digest} for n, digest in enumerate(("mapped-known", "mapped-new", "nowhere"))]
        self.assertEqual(self.deeper([{"md5": "mapped-known"}], files=files), (["1"], 10))
        self.assertEqual(self.deeper(ValueError("No catalogs installed"), files=files), (["0", "1"], 10))
        self.assertEqual(self.deeper([], files=files[2:]), (["2"], 10))
        self.assertEqual(self.deeper([{"md5": "other"}], files=files[2:]), ([], 10))

    def test_a_paper_that_is_here_is_not_new(self):
        papers = [{**self.remote_hit(n, "Glass", family="journals"), "doi": doi} for n, doi in enumerate(("10.1/known", "10.1/new"))]
        self.assertEqual(self.deeper([{"doi": "10.1/known"}], journals=papers), (["1"], 10))

    def test_library_cards_show_only_if_nothing_else_is_found(self):
        cards = [self.remote_hit(9, "Glass", family="metadata")]
        self.assertEqual(self.deeper([], metadata=cards), (["9"], 15))
        self.assertEqual(self.deeper([{"md5": "other"}], metadata=cards), ([], 10))

    def test_a_remembered_line_finds_its_book(self):
        line, book = "the lantern of the harbour burns all winter", self.remote_hit(4, "Glass")
        titles = [self.remote_hit(1, "Lantern")]
        self.assertEqual(self.deeper([], q=line, lines=[book]), (["4"], 22))
        self.assertEqual(self.deeper([], q=line, lines=[book], files=titles), (["1"], 10))
        self.assertEqual(self.deeper([{"md5": "known"}], q=line, lines=[book]), ([], 10))
        self.assertEqual(self.deeper([], lines=[book]), ([], 15))
        self.assertEqual(self.deeper([], q=line, lines=scry_lookup.ScryError("query_exposure_exhausted", 9)), ([], 24))

    def test_words_in_quotation_marks_are_a_line_at_once(self):
        book = self.remote_hit(4, "Glass")
        for q in ('"the lantern burns"', "“the lantern burns”", "« la lanterne brûle »", "「港の灯りは冬も消えない」"):
            with self.subTest(q=q):
                self.assertEqual(self.deeper([{"md5": "known"}], q=q, lines=[book], files=[self.remote_hit(1, "Lantern")]), (["4"], 7))
        self.assertEqual(self.deeper([], q='"glass"', lines=scry_lines.Unfit("Select a whole line."), files=[self.remote_hit(1, "Glass")]), (["1"], 10))

    def test_one_silent_part_does_not_hide_the_others(self):
        def lookup(*asked):
            if asked[4] == "metadata" or silent:
                raise scry_lookup.ScryError("query_exposure_exhausted")
            return [self.remote_hit(1, "Glass Towns")]

        silent = False
        with patch.object(scry_lookup, "lookup", side_effect=lookup):
            self.assertEqual(len(federation.remote("glass", "", "", 10)), 1)
            silent = True
            with self.assertRaisesRegex(scry_lookup.ScryError, "too wide"):
                federation.remote("glass", "", "", 10)

    def test_local_doi_without_fulltext(self):
        with (
            patch.object(federation, "installed", return_value=[]),
            patch.object(scimag, "lookup", return_value=[]),
            patch.object(federation.aa_dois, "contains", return_value=True),
        ):
            rows = federation.local(None, "all", "10.1234/example")
            self.assertEqual(rows[0]["source_id"], "scihub:10.1234/example")
            self.assertNotIn("md5", rows[0])

    def test_id_boundaries(self):
        with patch.object(releases, "ref", side_effect=lambda key: {"name": key[1]}):
            for family, key, name in [
                ("fiction", 999, "f_0.torrent"),
                ("nonfiction", 999, "r_000.torrent"),
                ("nonfiction", 1000, "r_1000.torrent"),
            ]:
                self.assertEqual(
                    releases.libgen_release({"source_id": f"libgenrs:{family}:{key}"})[
                        "name"
                    ],
                    name,
                )

    def test_mismatch_prevents_retrieval(self):
        with (
            patch.object(actions, "sources", return_value=[{"source_id": 100}]),
            patch.object(actions.retrieval, "download") as download,
        ):
            result = actions.save({"mode": "file", "md5": "a" * 32, "id": "101"}, None)
            self.assertIn("error", result)
            download.assert_not_called()

    def test_scimag_disagreement(self):
        with (
            patch.object(scimag, "lookup", return_value=[{"md5": "b" * 32}]),
            patch.object(actions.scimag_fetch, "download") as fetch,
        ):
            result = actions.save(
                {"mode": "scimag", "md5": "a" * 32, "doi": "10.1234/example"}, None
            )
            self.assertIn("error", result)
            fetch.assert_not_called()

    def test_local_paper_action(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(actions, "DOWNLOADS", Path(tmp)),
            patch.object(
                actions.open_papers, "download", return_value=Path(tmp) / "ok.pdf"
            ) as fetch,
        ):
            self.assertIn(
                "path", actions.save({"mode": "open", "doi": "10.1234/example"}, None)
            )
            fetch.assert_called_once_with("10.1234/example", Path(tmp))

    def test_native_md5_filename_and_packed_release(self):
        hit = {
            "md5": "d" * 32,
            "torrent_paths": [
                {"torrent_path": "external/libgen_li_comics/c_1133000.torrent"}
            ],
        }
        with patch.object(
            releases, "ref", return_value={"group_name": "libgen_li_comics"}
        ):
            (row,) = releases.native_releases(hit)
            self.assertTrue(row["match_hash"])
            hit["torrent_paths"][0]["file_level2"] = "packed.pdf"
            self.assertFalse(list(releases.native_releases(hit)))

    def test_overlapping_libgen_names(self):
        import json

        with TemporaryDirectory() as folder:
            name = "f_2535000.torrent"
            inventory = Path(folder) / "inventory.json"
            inventory.write_text(
                json.dumps(
                    [
                        dict(
                            btih=c * 40,
                            display_name=name,
                            group_name=g,
                            url="https://example.org/torrents/external/"
                            + g
                            + "/"
                            + name,
                        )
                        for c, g in [("a", "libgen_li_fic"), ("b", "libgen_rs_fic")]
                    ]
                )
            )
            with patch.object(releases, "INVENTORY", inventory):
                self.assertIsNone(releases.ref(name))
                self.assertEqual(
                    releases.libgen_release(dict(source_id="libgenrs:fiction:2535001"))[
                        "btih"
                    ],
                    "b" * 40,
                )
                self.assertEqual(
                    releases.ref("external/libgen_li_fic/" + name)["btih"], "a" * 40
                )
