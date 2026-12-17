# SPDX-License-Identifier: GPL-3.0-or-later
import datetime as dt, os, re, subprocess


def decide(tags, day, sha):
    current = "nightly-" + day
    if current in tags and tags[current] != sha:
        raise ValueError("Refusing to move existing " + current)
    previous = max(
        (t for t in tags if re.fullmatch(r"nightly-\d{4}-\d\d-\d\d", t)), default=""
    )
    return current, previous, current not in tags and tags.get(previous) != sha


if __name__ == "__main__":
    now = dt.datetime.now(dt.timezone.utc)
    stamp = int(now.timestamp()) - 1577836800
    day = (now + dt.timedelta(hours=8)).date().isoformat()
    tags = {
        t: subprocess.check_output(
            ["git", "rev-parse", f"refs/tags/{t}^{{commit}}"], text=True
        ).strip()
        for t in subprocess.check_output(
            ["git", "tag", "-l", "nightly-*"], text=True
        ).splitlines()
        if re.fullmatch(r"nightly-\d{4}-\d\d-\d\d", t)
    }
    tag, prev, changed = decide(tags, day, os.environ["GITHUB_SHA"])
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        print(
            f"tag={tag}\nprev={prev}\nbuild={str(changed).lower()}\nversion={stamp>>24}.{(stamp>>16)&255}.{stamp&65535}",
            file=f,
        )
