"""Daily homepage and PHP checks. Never log targets, responses or exceptions."""
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

STATE = Path("php-state.json")


def check(url):
    results = []
    for attempt in range(3):
        if attempt:
            time.sleep(3)
        try:
            with urlopen(Request(url, headers={"User-Agent": "WebsiteMonitor/1.0"}),
                         timeout=10) as response:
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


def php_news(page, seen):
    ids, lines = [], []
    latest = None
    security_released = False
    for article in re.findall(r"<article\b.*?</article>", page, re.S | re.I):
        heading = re.search(r'<h2[^>]*>.*?<a[^>]*id="([^"]+)"[^>]*>(.*?)</a>', article, re.S)
        if not heading:
            continue
        key, title = heading[1], plain(heading[2])
        if not re.fullmatch(r"\d{4}-\d\d-\d\d-\d+", key):
            continue
        body = plain(article.split("</h2>")[-1])
        if re.search("upcoming.*security|security.*upcoming", title, re.I):
            if not security_released:
                lines.append(title + " — " + body.split(". ")[0].rstrip(".") + ".")
        elif re.search(r"PHP \d+\.\d+\.\d+\b.*Released", title, re.I):
            security = "newsentry--security" in article or bool(
                re.search(r"security (release|fix|update|vulnerabilit)", body, re.I))
            security_released |= security
            latest = latest or key[:10]
            ids.append(key)
            if (seen is None and key[:10] == latest) or (seen is not None and key not in seen):
                lines.append(("Security: " if security else "Update: ") + title)
    if not ids:
        raise ValueError()
    prefix = "PHP latest: " if seen is None else "PHP: "
    return prefix + ("\n".join(lines) if lines else "No new releases or upcoming security notices."), ids


def main():
    if not all(os.getenv(key, "").strip() for key in ("MONITORED_WEBSITES", "PUSHOVER_USER_KEY", "PUSHOVER_API_TOKEN")):
        print("Waiting for repository secrets. No checks or notifications sent.")
        return
    report = websites(os.environ["MONITORED_WEBSITES"])
    ids = None
    try:
        seen = json.loads(STATE.read_text()) if STATE.exists() else None
        with urlopen("https://www.php.net/", timeout=20) as response:
            news, ids = php_news(response.read().decode(), seen)
    except Exception:
        news = "PHP: Could not verify announcements."
    notify(report + "\n" + news)
    if ids:
        STATE.write_text(json.dumps(ids))


def notify(report):
    from urllib.parse import urlencode
    payload = urlencode({
        "token": os.environ["PUSHOVER_API_TOKEN"].strip(),
        "user": os.environ["PUSHOVER_USER_KEY"].strip(),
        "title": "Daily website and PHP check",
        "message": report if len(report) <= 1024 else report[:1021] + "...",
    }).encode()
    with urlopen("https://api.pushover.net/1/messages.json", data=payload, timeout=25) as response:
        if json.load(response).get("status") != 1:
            raise ValueError()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Check configuration or delivery. Details suppressed for privacy.") from None
