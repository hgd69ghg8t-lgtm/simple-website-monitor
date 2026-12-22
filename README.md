# Simple website monitor

One morning report via Pushover. Python 3.11+ with no added packages.
GitHub Actions requests a run at 8 am Pacific/Auckland. GitHub can delay runs
and disables scheduled workflows after 60 days of inactivity in public repositories.
Check the Actions tab if a report is missing.

## Set up

Use main as the default branch. In Settings → Secrets and variables → Actions,
choose New repository secret for each value. Never paste these into code or issues.

1. MONITORED_WEBSITES holds one line per site. Use a single word for the label
   followed by one or more public HTTPS homepages separated by spaces.
   For example, use one line containing Demo https://example.com https://www.example.com
2. Install [Pushover](https://pushover.net/) on your phone, sign in and allow
   notifications. Copy your dashboard User Key to PUSHOVER_USER_KEY.
3. [Register an application](https://pushover.net/apps/build) called Website Monitor.
   Save its API Token/Key as PUSHOVER_API_TOKEN. Keep both keys private.
4. Open Actions → Daily check → Run workflow on main. Confirm delivery.
   Without all three secrets the workflow exits without checking or sending.
   Each report lists upcoming critical PHP patches, confirms none were announced,
   or says the announcement check could not be verified.
   Expand a critical alert in Pushover to open the official PHP announcement.
   If the article link is unavailable, the link opens PHP's news homepage.
   To troubleshoot a 302, select the optional redirect diagnostic on a manual run.
   It sends a separate pass in the same notification, comparing redirects with
   and without temporary cookies. URLs omit queries and fragments.

## Privacy and limits

Workflow timing and job success are public. The report includes failed site labels and hostnames. Pushover delivers it to all devices on your account by default.
The runner and Pushover process the data. Anyone able to change
the workflow or main branch could expose secrets. Restrict write access, review
changes before merging, keep debug logging off and hide lock-screen previews.
Only use public homepages without credentials. A 200 HTTPS response after redirects
counts as online. This cannot detect a maintenance page returning 200. Failures
are retried twice. A block or timeout is inconclusive from one monitoring location.
PHP checks use the news articles at https://www.php.net/ and depend on their markup.
Run python3 -m unittest locally to test without sending messages.
