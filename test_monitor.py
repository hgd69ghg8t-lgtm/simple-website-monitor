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
        first, ids = m.php_news(old, None)
        self.assertIn("Update", first)
        self.assertIn("Thursday", m.php_news(warning + old, ids)[0])
        news, ids = m.php_news(fix + warning + old, ids)
        self.assertIn("Security", news)
        self.assertNotIn("Thursday", news)
        self.assertIn("No new", m.php_news(fix + warning + old, ids)[0])
        with self.assertRaises(ValueError):
            m.php_news("unknown", ids)

    @patch("monitor.time.sleep")
    @patch("monitor.urlopen")
    def test_retries(self, fetch, sleep):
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
