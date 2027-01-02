from __future__ import annotations

import unittest
from unittest.mock import patch

import net
import web_page

PAGE = b"<html><body>A page</body></html>"


class WebPageTests(unittest.TestCase):
    def setUp(self):
        web_page._rules.clear()
        self.sites, self.asked = {"https://museum.example/robots.txt": ("200", b"User-agent: *\nDisallow: /private/"), "https://museum.example/show": ("200", PAGE)}, []
        self.enterContext(patch.object(net.sg_tunnel, "fetch_http", self.answer))
        self.enterContext(patch.object(net.sg_tunnel, "tunnel_host", lambda: "made-up"))
        self.enterContext(patch.object(web_page, "AGAIN_SECONDS", 0))

    def answer(self, url, path, _limit, _seconds, _host):
        self.asked.append(url)
        found = self.sites.get(url, ("404", b""))
        if isinstance(found, Exception):
            raise found
        path.write_bytes(found[1] if found[0] == "200" else b"")
        return {"status": found[0], "redirect_url": found[1].decode() if found[0][0] == "3" else ""}

    def refused(self, address):
        with self.assertRaises(web_page.Refused) as told:
            web_page.fetch(address)
        return told.exception.reason

    def test_a_page_comes_with_its_last_address_and_the_rules_are_asked_once(self):
        self.sites["https://museum.example/old"] = ("301", b"https://museum.example/show")
        self.assertEqual(web_page.fetch("https://museum.example/old#part"), ("https://museum.example/show", PAGE))
        web_page.fetch(" https://MUSEUM.example/show ")
        self.assertEqual(self.asked.count("https://museum.example/robots.txt"), 1)

    def test_the_rules_of_a_site_are_obeyed_also_after_a_redirect(self):
        self.sites |= {"https://museum.example/private/a": ("200", PAGE), "https://museum.example/way": ("302", b"https://museum.example/private/a")}
        for path in ("private/a", "way"):
            self.assertEqual(self.refused(f"https://museum.example/{path}"), "robots")
        self.assertNotIn("https://museum.example/private/a", self.asked)
        self.sites["https://other.example/robots.txt"] = ("200", b"User-agent: SwarmhollerLibrary\nDisallow: /")
        self.assertEqual(self.refused("https://other.example/"), "robots")

    def test_no_rules_mean_yes_and_silent_rules_mean_no(self):
        self.sites |= {"https://free.example/": ("200", PAGE), "https://ill.example/": ("200", PAGE), "https://ill.example/robots.txt": ("503", b"")}
        self.assertEqual(web_page.fetch("https://free.example"), ("https://free.example/", PAGE))
        self.assertEqual(self.refused("https://ill.example/"), "no_answer")

    def test_only_public_addresses_are_asked(self):
        for address in (None, 3, "", "http://museum.example/", "https://127.0.0.1/", "https://[::1]/", "https://localhost/", "https://museum.example:8443/", "https://me:word@museum.example/", "file:///c:/a", "https://museum.example/a b", "https://museum.example\\@127.0.0.1/", "https://museum.example/" + "x" * 2000, "https://10.0.0.1.example.1/"):
            self.assertEqual(self.refused(address), "no_address", address)
        self.sites["https://museum.example/in"] = ("302", b"https://127.0.0.1/secret")
        self.assertEqual(self.refused("https://museum.example/in"), "no_answer")
        self.assertEqual(set(self.asked), {"https://museum.example/robots.txt", "https://museum.example/in"})

    def test_each_trouble_has_its_reason(self):
        for number, (found, reason) in enumerate({("403", b""): "closed", ("429", b""): "closed", ("410", b""): "not_found", ("500", b""): "no_answer", ("200", b"x" * 50): "too_large"}.items()):
            self.sites[f"https://museum.example/{number}"] = found
            with patch.object(web_page, "LARGEST", 40):
                self.assertEqual(self.refused(f"https://museum.example/{number}"), reason)
        for wrong, reason in ((OSError("curl (exit 63)"), "too_large"), (OSError("worker is busy: no place is free for one more transfer"), "busy"), (TimeoutError("late"), "no_answer")):
            self.sites["https://museum.example/wrong"] = wrong
            with patch.object(web_page, "SECONDS", 0.3):
                self.assertEqual(self.refused("https://museum.example/wrong"), reason)
        with patch.object(net.sg_tunnel, "tunnel_host", lambda: ""):
            self.assertEqual(self.refused("https://museum.example/show"), "off")


if __name__ == "__main__":
    unittest.main()
