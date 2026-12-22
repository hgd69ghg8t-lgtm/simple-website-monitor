import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError
import monitor as m


def entry(day, title, body=""):
    return f'<article><h2><a id="2026-01-{day}-1">{title}</a></h2>{body}</article>'


class Tests(unittest.TestCase):
    def test_php(self):
        old = entry("01", "PHP 8.3.1 Released!")
        warning = entry("02", "Upcoming critical PHP security release", "Scheduled for Thursday.")
        fix = entry("03", "PHP 8.3.2 Released!", "This is a security release.")
        self.assertEqual(m.php_news(old), "")
        self.assertIn("Thursday", m.php_news(warning + old))
        self.assertEqual(m.php_news(fix + warning + old), "")
        self.assertEqual(m.php_news(warning.replace("critical", "high") + old), "")
        self.assertEqual(m.php_news(warning.replace("Thursday", "1 January 2020") + old), "")
        self.assertIn("critical", m.php_news(warning.replace("critical", "").replace(
            "Thursday.", "Thursday. The highest severity is CRITICAL.") + old))
        with self.assertRaises(ValueError):
            m.php_news("unknown")

    @patch("monitor.trace", side_effect=["302 to example.com/ → 302 (loop)", "200"])
    def test_trace(self, trace):
        result = m.diagnostics("Demo https://example.com")
        self.assertIn("loop", result)
        self.assertIn("With cookies: 200", result)

    @patch("monitor.time.sleep")
    @patch("monitor.build_opener")
    def test_retries(self, factory, sleep):
        fetch = factory.return_value.open
        url = "https://example.com"
        ok = MagicMock()
        ok.__enter__.return_value.status = 200
        ok.__enter__.return_value.url = url
        fetch.side_effect = [TimeoutError(), TimeoutError(), ok]
        self.assertEqual(m.check(url), "online")
        self.assertEqual(fetch.call_count, 3)
        for code, expected in [(403, "could not verify"), (503, "server errors")]:
            fetch.side_effect = HTTPError(url, code, "", {}, None)
            self.assertIn(expected, m.check(url))

    @patch("monitor.check", return_value="online")
    def test_groups(self, check):
        self.assertEqual(m.websites("Demo https://example.com https://www.example.com"),
                         "Websites: All 1 online.")
        self.assertEqual(check.call_count, 2)

    @patch.dict(m.os.environ, PUSHOVER_USER_KEY="mock-user", PUSHOVER_API_TOKEN="mock-token")
    @patch("monitor.urlopen")
    def test_pushover(self, fetch):
        from urllib.parse import parse_qs
        reply = fetch.return_value.__enter__.return_value
        reply.read.return_value = b'{"status":1}'
        m.notify("Example & PHP")
        payload = parse_qs(fetch.call_args.kwargs["data"].decode())
        self.assertEqual(payload["message"], ["Example & PHP"])
        self.assertEqual(payload["user"], ["mock-user"])
        self.assertNotIn("url", payload)
        url = "https://www.php.net/news/2026-01-02-1/critical-release"
        m.notify("Critical release", url=url)
        payload = parse_qs(fetch.call_args.kwargs["data"].decode())
        self.assertEqual(payload["url"], [url])
        self.assertIn("PHP", payload["url_title"][0])
        reply.read.return_value = b'{"status":0}'
        with self.assertRaises(ValueError):
            m.notify("Example")

    @patch.dict(m.os.environ, clear=True)
    @patch("monitor.urlopen")
    def test_no_setup(self, fetch):
        m.main()
        fetch.assert_not_called()

    @patch.dict(m.os.environ, MONITORED_WEBSITES="Demo https://example.com",
                PUSHOVER_USER_KEY="mock-user", PUSHOVER_API_TOKEN="mock-token")
    @patch("monitor.check", return_value="could not verify")
    @patch("monitor.urlopen", side_effect=TimeoutError)
    @patch("monitor.notify")
    @patch("builtins.print")
    def test_private_failure(self, output, notify, fetch, check):
        m.main()
        output.assert_not_called()
        self.assertIn("Demo", notify.call_args.args[0])
        self.assertIn("PHP: Could not verify", notify.call_args.args[0])


    @patch("monitor.time.sleep")
    def test_redirect_cookie_and_loop(self, sleep):
        from email.message import Message
        from io import BytesIO
        from urllib.request import HTTPSHandler
        from urllib.response import addinfourl

        seen = []
        url = "https://example.com/"

        def respond(handler, request):
            cookie = request.get_header("Cookie")
            seen.append(cookie)
            headers = Message()
            status = 200 if cookie and request.full_url == url else 302
            if status == 302:
                headers["Set-Cookie"] = "visit=yes; Path=/; Secure"
                headers["Location"] = request.full_url
            response = addinfourl(BytesIO(), headers, request.full_url, status)
            response.msg = "OK" if status == 200 else "Found"
            return response

        with patch.object(HTTPSHandler, "https_open", respond):
            self.assertEqual(m.check(url), "online")
            self.assertEqual(m.check(url), "online")
            self.assertEqual(seen, [None, "visit=yes"] * 2)
            self.assertEqual(m.check(url + "loop"), "could not verify (HTTP 302)")

    @patch.dict(m.os.environ, MONITORED_WEBSITES="Demo https://example.com",
                PUSHOVER_USER_KEY="mock-user", PUSHOVER_API_TOKEN="mock-token",
                TRACE_REDIRECTS="false")
    @patch("monitor.websites", return_value="Websites: All 7 online.")
    @patch("monitor.urlopen")
    @patch("monitor.notify")
    def test_daily_php_status(self, notify, fetch, websites):
        reply = fetch.return_value.__enter__.return_value
        old = entry("01", "PHP 8.3.1 Released!")
        reply.read.return_value = old.encode()
        m.main()
        notify.assert_called_once_with("Websites: All 7 online.\nPHP: No upcoming critical patches announced.")
        reply.read.return_value = (entry("02", "Upcoming critical PHP security release",
                                         "Scheduled for Thursday.") + old).encode()
        m.main()
        self.assertEqual(notify.call_args.kwargs["url"], "https://www.php.net/")
        self.assertIn("Thursday", notify.call_args.args[0])
        self.assertNotIn("No upcoming", notify.call_args.args[0])
        reply.read.return_value = b"unexpected page"
        m.main()
        self.assertIn("Could not verify", notify.call_args.args[0])
        self.assertNotIn("No upcoming", notify.call_args.args[0])

    def test_announcement_link(self):
        path = "/news/2026-01-02-1/critical-release"
        old = entry("01", "PHP 8.3.1 Released!")
        warning = entry("02", "Upcoming critical PHP security release")
        for href in (path, "https://www.php.net" + path):
            links = []
            m.php_news(warning.replace("<a ", f'<a href="{href}" ') + old, links=links)
            self.assertEqual(links, ["https://www.php.net" + path])
        self.assertEqual(m.announcement_url('<a href="https://example.org/news/x">'),
                         "https://www.php.net/")
