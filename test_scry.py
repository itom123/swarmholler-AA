import json
import os
import sys
import tempfile
import types
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import scry_lookup
from scry_lookup import ScryError, lookup


def row(title, author="", record_id="md5:" + "d" * 32, close=0):
    return [title, author, 2001, "en", "epub", record_id, "book_nonfiction", "files", [], "2026-02-08", 1, 0, 10, [], [], [], close]


def refusal(code):
    text = json.dumps({"error": {"code": code, "message": "no"}}) + "\n\nSign in again."
    return json.dumps({"id": 1, "result": {"content": [{"text": text, "type": "text"}], "isError": True}})


@patch("scry_lookup.scry_sql")
class ScrySearch(unittest.TestCase):
    def test_doi_search(self, sql):
        doi = "10.1145/359340.359342"
        digest = "c" * 32
        sql.return_value = json.dumps(
            {
                "rows": [
                    [
                        "A method",
                        "Rivest",
                        1978,
                        "en",
                        "pdf",
                        "md5:" + digest,
                        "journal_article",
                        "journals",
                        [doi, "10.1234/noise"],
                        "2026-02-08",
                        1,
                        1,
                        4200,
                        [digest],
                        ["a" * 40],
                        ["b" * 64],
                        0,
                    ]
                ]
            }
        )
        (hit,) = lookup("https://doi.org/" + doi, "", "", 1)
        query = sql.call_args.args[0]
        self.assertIn("family='journals'", query)
        self.assertIn("has(doi, unhex('" + doi.encode().hex() + "'))", query)
        self.assertEqual(hit["doi"], doi)
        self.assertEqual(hit["url"], "https://doi.org/" + doi)
        self.assertEqual(hit["md5"], digest)
        self.assertTrue(hit["has_paper_fulltext"])
        self.assertTrue(hit["has_file"])
        self.assertEqual(hit["snapshot"], "2026-02-08")
        self.assertEqual(hit["filesize"], 4200)
        self.assertEqual(hit["sha1_candidates"], ["a" * 40])
        self.assertEqual(hit["sha256_candidates"], ["b" * 64])
        self.assertNotIn("md5_candidates", hit)

    def test_category(self, sql):
        sql.return_value = '{"rows":[]}'
        lookup("", "Science", "", 222, content_type="magazine")
        query = sql.call_args.args[0]
        self.assertIn("content_type='magazine'", query)
        self.assertIn("family='files'", query)
        self.assertIn("LIMIT 100", query)
        self.assertEqual(sql.call_args.kwargs["max_seconds"], 10)

    def test_metadata_only(self, sql):
        sql.return_value = json.dumps(
            {
                "rows": [
                    [
                        "Something",
                        "",
                        0,
                        "",
                        "",
                        "oclc:20",
                        "book_unknown",
                        "metadata",
                        [],
                        "2026-02-08",
                        0,
                        0,
                        0,
                        ["c" * 32],
                        [],
                        [],
                        0,
                    ]
                ]
            }
        )
        (hit,) = lookup("something", "", "", 1, family="metadata")
        self.assertEqual(hit["record_id"], "oclc:20")
        self.assertNotIn("md5", hit)
        self.assertNotIn("doi", hit)
        self.assertFalse(hit["has_file"])
        self.assertEqual(hit["md5_candidates"], ["c" * 32])

    def test_no_false_md5(self, sql):
        sql.return_value = json.dumps(
            {
                "rows": [
                    [
                        "Test",
                        "",
                        2025,
                        "",
                        "",
                        "doi:10.1234/AB",
                        "journal_article",
                        "journals",
                        [],
                        "2026-02-08",
                        0,
                        0,
                        0,
                        ["c" * 32],
                        [],
                        [],
                        0,
                    ]
                ]
            }
        )
        (hit,) = lookup("test", "", "", 1, family="journals")
        self.assertNotIn("md5", hit)
        self.assertEqual(hit["doi"], "10.1234/ab")

    def test_rejected_filters(self, sql):
        for kwargs in [{"family": "bogus"}, {"content_type": "bad'"}]:
            with self.assertRaises(ValueError):
                lookup("test", "", "", 1, **kwargs)
        sql.assert_not_called()

    def test_words_are_found_with_and_without_accents_and_capitals(self, sql):
        sql.return_value = '{"rows":[]}'
        lookup("\u00c9mile Zola", "", "", 5)
        query = sql.call_args.args[0]
        self.assertIn("hasAnyTokens(search_text_lc,['\u00e9mile','\u00c9mile','emile'])", query)
        self.assertIn("tokens('zola')", query)
        lookup("\u041d\u0430\u043a\u0430\u0437\u0430\u043d\u0438\u0435", "", "", 5)
        self.assertIn("'\u043d\u0430\u043a\u0430\u0437\u0430\u043d\u0438\u0435','\u041d\u0430\u043a\u0430\u0437\u0430\u043d\u0438\u0435','\u041d\u0410\u041a\u0410\u0417\u0410\u041d\u0418\u0415'", sql.call_args.args[0])

    def test_chinese_and_korean_words(self, sql):
        sql.return_value = '{"rows":[]}'
        for word in ("\u7ea2\u697c\u68a6", "\ucc44\uc2dd\uc8fc\uc758\uc790"):
            lookup(word, "", "", 5)
            self.assertIn(f"search_text_cjk LIKE '%{word}%'", sql.call_args.args[0])
        lookup("\u5df4\u91d1 \u5bb6", "", "", 5)
        self.assertIn("multiSearchAnyCaseInsensitiveUTF8(concat(title,' ',author),['\u5bb6'])", sql.call_args.args[0])
        sql.reset_mock()
        with self.assertRaisesRegex(ValueError, "two or more"):
            lookup("\u5bb6", "", "", 5)
        sql.assert_not_called()

    def test_a_short_isbn_becomes_the_long_one(self, sql):
        sql.return_value = '{"rows":[]}'
        for asked in ("0262033844", "ISBN 0-262-03384-4", "978-0-262-03384-8"):
            lookup(asked, "", "", 5)
            self.assertIn("has(isbn13,'9780262033848')", sql.call_args.args[0])
        self.assertEqual(scry_lookup.parse_isbn("080442957X"), "9780804429573")
        self.assertIsNone(scry_lookup.parse_isbn("1984"))

    def test_a_wrong_book_under_an_isbn_goes_last(self, sql):
        rows = [row("Puzzle Daily"), row("Made-up Algorithms"), row("Made-up Algorithms, Third Edition"), row("")]
        sql.return_value = json.dumps({"rows": rows})
        titles = [hit["title"] for hit in lookup("9780262033848", "", "", 5)]
        self.assertEqual(titles, ["Made-up Algorithms", "Made-up Algorithms, Third Edition", "Puzzle Daily", ""])

    def test_a_usual_title_under_an_isbn_goes_before_a_bundle(self, sql):
        rows = [row("Tides and Other Seas"), *[row("Tides: A Short History of Water")] * 3]
        sql.return_value = json.dumps({"rows": rows})
        self.assertEqual(lookup("9780262033848", "", "", 5)[-1]["title"], "Tides and Other Seas")

    def test_an_empty_title_is_no_match_for_an_author(self, sql):
        sql.return_value = json.dumps({"rows": []})
        lookup("", "", "Maker", 5)
        self.assertNotIn("4*(", sql.call_args.args[0])
        lookup("", "Tides", "Maker", 5)
        self.assertIn("4*(", sql.call_args.args[0])

    def test_the_order_is_made_from_a_limited_number_of_matches(self, sql):
        sql.return_value = json.dumps({"rows": [row("Invisible Towns", "Ada Maker", close=7)]})
        (hit,) = lookup("", "Invisible Towns", "Maker", 5)
        query = " ".join(sql.call_args.args[0].split())
        self.assertIn(f"LIMIT {scry_lookup.CONSIDERED}) ORDER BY closeness DESC", query)
        self.assertTrue(query.endswith("LIMIT 5"))
        self.assertIn("='invisible towns')", query)
        self.assertEqual(hit["closeness"], 7)


class ScryAnswers(unittest.TestCase):
    def test_a_refusal_says_why(self):
        for code, status, words in [
            ("unauthorized", 403, "key"),
            ("insufficient_credits", 402, "credit"),
            ("rate_limited", 429, "busy"),
            ("query_exposure_exhausted", 400, "too wide"),
            ("internal_error", 502, "did not answer"),
        ]:
            with self.subTest(code), self.assertRaisesRegex(ScryError, words) as caught:
                scry_lookup.read_answer(refusal(code))
            self.assertEqual((caught.exception.code, caught.exception.status), (code, status))

    def test_the_cost_is_counted_also_for_a_refusal(self):
        spent = []
        with patch("scry_lookup.scry_sql", side_effect=['{"rows":[],"spend_nanodollars":7}', ScryError("rate_limited", 3)]):
            lookup("glass", "", "", 5, spent=spent)
            with self.assertRaises(ScryError):
                lookup("glass", "", "", 5, spent=spent)
        self.assertEqual(spent, [7, 3])

    def test_the_credit_is_all_money_that_can_pay_for_a_search(self):
        account = '{"jev_credit_balance_nanodollars":2000,"paid_balance_nanodollars":5,"promo_credit_balance_nanodollars":0,"scry_credit_balance_nanodollars":400}'
        with patch.object(scry_lookup, "ask_scry", return_value=account):
            self.assertEqual(scry_lookup.scry_credit(), 405)

    def test_an_answer_in_a_stream(self):
        answer = json.dumps({"result": {"content": [{"text": '{"rows":[]}'}], "isError": False}})
        self.assertEqual(scry_lookup.read_answer("event: message\ndata: " + answer + "\n\n"), '{"rows":[]}')

    def test_each_question_has_a_limit_on_its_cost(self):
        answer = json.dumps({"result": {"content": [{"text": '{"rows":[]}'}]}}).encode()
        response = types.SimpleNamespace(read=lambda: answer)
        with (
            patch.object(scry_lookup, "scry_key", return_value="made-up"),
            patch("urllib.request.urlopen", return_value=nullcontext(response)) as sent,
        ):
            scry_lookup.scry_sql("SELECT 1", 10)
        asked = json.loads(sent.call_args.args[0].data)["params"]["arguments"]
        self.assertEqual(asked["budget_nanodollars"], scry_lookup.BUDGET_NANODOLLARS)
        self.assertEqual(asked["max_staleness_seconds"], scry_lookup.SAME_ANSWER_SECONDS)

    def test_no_connection_and_no_key(self):
        with (
            patch.object(scry_lookup, "scry_key", return_value="made-up"),
            patch("urllib.request.urlopen", side_effect=OSError),
            self.assertRaisesRegex(ScryError, "did not answer"),
        ):
            scry_lookup.scry_sql("SELECT 1", 10)
        with (
            patch.object(scry_lookup, "scry_key", return_value=""),
            patch("urllib.request.urlopen") as sent,
            self.assertRaisesRegex(ScryError, "SCRY_API_KEY"),
        ):
            scry_lookup.scry_sql("SELECT 1", 10)
        sent.assert_not_called()

    def test_where_the_key_comes_from(self):
        stored = {"SCRY_API_KEY": (" stored ", 1)}
        settings = types.SimpleNamespace(
            HKEY_CURRENT_USER=0,
            OpenKey=lambda *_: nullcontext(stored),
            QueryValueEx=lambda found, name: found[name] if name in found else (_ for _ in ()).throw(FileNotFoundError()),
        )
        with (
            tempfile.TemporaryDirectory() as home,
            patch.object(Path, "home", return_value=Path(home)),
            patch.object(sys, "platform", "win32"),
            patch.dict(sys.modules, winreg=settings),
            patch.dict(os.environ, SCRY_API_KEY="given"),
        ):
            self.assertEqual(scry_lookup.scry_key(), "given")
            del os.environ["SCRY_API_KEY"]
            self.assertEqual(scry_lookup.scry_key(), "stored")
            stored.clear()
            self.assertEqual(scry_lookup.scry_key(), "")
            (Path(home) / ".scry-key").write_text("filed\n")
            self.assertEqual(scry_lookup.scry_key(), "filed")


if __name__ == "__main__":
    unittest.main()
