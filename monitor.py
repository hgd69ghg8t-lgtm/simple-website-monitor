"""Daily homepage and PHP checks. Never log targets, responses or exceptions."""
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.cookiejar import CookieJar
from urllib.request import HTTPRedirectHandler, HTTPCookieProcessor, build_opener
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen




def check(url):
    results = []
    for attempt in range(3):
        if attempt:
            time.sleep(3)
        try:
            # Each attempt has its own in-memory cookies, including redirects.
            opener = build_opener(HTTPCookieProcessor(CookieJar()))
            request = Request(url, headers={"User-Agent": "WebsiteMonitor/1.0"})
            with opener.open(request, timeout=10) as response:
                if response.status == 200 and response.url.startswith("https://"):
                    return "online"
                results.append(response.status)
        except HTTPError as exc:
            results.append(exc.code)
            exc.close()
        except Exception:
            results.append(None)
    if all(code and 500 <= code < 600 for code in results):
        return f"server errors (last HTTP {results[-1]})"
    if all(code in (404, 410) for code in results):
        return "page missing"
    return "could not verify" + (f" (HTTP {results[-1]})" if results[-1] else "")


def websites(config):
    groups = {}
    for line in config.splitlines():
        if not line.strip():
            continue
        label, *urls = line.split()
        if not urls or label in groups:
            raise ValueError()
        for url in urls:
            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.hostname or parts.username is not None:
                raise ValueError()
        groups[label] = urls
    if not groups:
        raise ValueError()
    failures = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        jobs = {name: [(url, pool.submit(check, url)) for url in urls]
                for name, urls in groups.items()}
        for name, checks in jobs.items():
            errors = [f"{urlsplit(url).netloc} {job.result()}" for url, job in checks
                      if job.result() != "online"]
            if errors:
                failures.append(name + " — " + ", ".join(errors))
    if not failures:
        return f"Websites: All {len(groups)} online."
    return f"Websites: {len(groups)-len(failures)}/{len(groups)} verified.\n" + "\n".join(failures)


def plain(fragment):
    return " ".join(html.unescape(re.sub("<[^>]+>", " ", fragment)).split())


def announcement_url(heading):
    from urllib.parse import urljoin
    match = re.search(r"""<a\b[^>]*?\shref\s*=\s*["']([^"']+)["']""", heading, re.I)
    home = "https://www.php.net/"
    if match:
        url = urljoin(home, html.unescape(match[1]))
        if re.fullmatch(r"https://(?:www\.)?php\.net/news/[a-zA-Z0-9_./-]+", url):
            return url
    return home


def php_news(page, today=None, *, links=None):
    today = today or datetime.now(timezone.utc).date()
    found_release = False
    released = False
    notices = []
    for article in re.findall(r"<article\b.*?</article>", page, re.S | re.I):
        heading = re.search(r"<h2\b[^>]*>(.*?)</h2>", article, re.S | re.I)
        if not heading:
            continue
        title = plain(heading[1])
        body = plain(article[heading.end():])
        if re.search(r"PHP \d+\.\d+\.\d+\b.*Released", title, re.I):
            found_release = True
            if "newsentry--security" in article or re.search(
                    r"security (release|fix|update|vulnerabilit)", body, re.I):
                released = True
            continue
        if not re.search(r"\bupcoming\b", title, re.I) or not re.search(
                r"\bsecurity\b", title, re.I):
            continue
        critical = re.search(r"\bcritical\b", title, re.I) or re.search(
            r"\b(?:highest )?severity(?: rating)?(?: is|:)?\s+critical\b", body, re.I)
        if not critical or re.search(r"\b(?:non[- ]critical|cancelled|canceled)\b", title, re.I):
            continue
        date = re.search(r"\b\d{1,2} [A-Za-z]+ \d{4}\b", body)
        if date:
            scheduled = datetime.strptime(date[0], "%d %B %Y").date()
            if scheduled < today or (scheduled == today and released):
                continue
        elif released:
            continue
        if links is not None:
            links.append(announcement_url(heading[1]))
        notices.append("PHP: Upcoming critical security release. " + body.split(". ")[0].rstrip(".") + ".")
    if not found_release:
        raise ValueError()
    return "\n".join(notices)


def trace(url, cookies=False):
    hops = []

    class Redirects(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            target = urlsplit(newurl)
            if target.scheme != "https":
                hops.append(f"{code} non-HTTPS redirect")
                return None
            dest = target.hostname + target.path[:45]
            if headers.get("Set-Cookie"):
                dest += " (sets cookie)"
            hops.append(f"{code} to {dest}")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    handlers = [Redirects()]
    if cookies:
        handlers.append(HTTPCookieProcessor(CookieJar()))
    try:
        with build_opener(*handlers).open(Request(url, headers={"User-Agent": "WebsiteMonitor/1.0"}),
                                           timeout=10) as result:
            end = str(result.status)
    except HTTPError as exc:
        end = str(exc.code)
        if "infinite loop" in str(exc.reason):
            end += " (loop)"
        elif exc.code == 302 and not exc.headers.get("Location"):
            end += " (missing destination)"
        exc.close()
    except Exception:
        end = "unverified"
    if len(hops) > 2:
        hops = hops[:2] + [f"{len(hops)} redirects total"]
    return " → ".join(hops + [end])


def diagnostics(config):
    def probe(url):
        first = trace(url)
        if "302" in first:
            return urlsplit(url).hostname + ": " + first + "\nWith cookies: " + trace(url, True)
        return ""
    urls = [u for line in config.splitlines() for u in line.split()[1:]]
    with ThreadPoolExecutor(max_workers=10) as pool:
        details = list(filter(None, pool.map(probe, urls)))
    return "\n".join(details) or "No HTTP 302 reproduced in the diagnostic pass."


def main():
    if not all(os.getenv(key, "").strip() for key in ("MONITORED_WEBSITES", "PUSHOVER_USER_KEY", "PUSHOVER_API_TOKEN")):
        print("Waiting for repository secrets. No checks or notifications sent.")
        return
    links = []
    report = websites(os.environ["MONITORED_WEBSITES"])
    try:
        with urlopen("https://www.php.net/", timeout=20) as response:
            news = php_news(response.read().decode(), links=links)
    except Exception:
        links.clear()
        news = "PHP: Could not verify upcoming critical releases."
    report += "\n" + (news or "PHP: No upcoming critical patches announced.")
    if os.getenv("TRACE_REDIRECTS") == "true":
        report += "\n" + diagnostics(os.environ["MONITORED_WEBSITES"])
    if links:
        for url in links[1:]:
            report += "\n" + url
        notify(report, url=links[0])
    else:
        notify(report)


def notify(report, *, url=None):
    from urllib.parse import urlencode
    fields = {
        "token": os.environ["PUSHOVER_API_TOKEN"].strip(),
        "user": os.environ["PUSHOVER_USER_KEY"].strip(),
        "title": "Daily website and PHP check",
        "message": report if len(report) <= 1024 else report[:1021] + "...",
    }
    if url:
        fields["url"] = url
        fields["url_title"] = ("View PHP announcements" if url == "https://www.php.net/"
                               else "Read the PHP security announcement")
    payload = urlencode(fields).encode()
    with urlopen("https://api.pushover.net/1/messages.json", data=payload, timeout=25) as response:
        if json.load(response).get("status") != 1:
            raise ValueError()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Check configuration or delivery. Details suppressed for privacy.") from None
