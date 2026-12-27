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


def plan(tags, day, sha, event, ref, requested, test_release=False, stable_tag=""):
    # A manual build is a dry run unless pinned to the exact main commit.
    if stable_tag:
        if test_release or event != "workflow_dispatch" or not requested:
            raise ValueError("Stable releases require a separate, pinned manual dispatch")
        if not re.fullmatch(r"v[1-9][0-9]{0,8}", stable_tag):
            raise ValueError("Stable tags must match the updater format vN")
    if test_release and (event != "workflow_dispatch" or not requested):
        raise ValueError("Test releases require manual dispatch with a main SHA")
    if event == "workflow_dispatch" and requested:
        if ref != "refs/heads/main" or requested != sha:
            raise ValueError("Publishing requires the full current main SHA")
    elif event != "schedule" or ref != "refs/heads/main":
        return decide({}, day, sha)
    if stable_tag:
        return stable_tag, "", True
    if test_release:
        return f"test-{day}-{sha[:12]}", max(tags, default=""), True
    return decide(tags, day, sha)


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
    tag, prev, changed = plan(
        tags,
        day,
        os.environ["GITHUB_SHA"],
        os.getenv("GITHUB_EVENT_NAME"),
        os.getenv("GITHUB_REF"),
        os.getenv("PUBLISH_SHA"),
        os.getenv("TEST_RELEASE") == "true",
        os.getenv("STABLE_TAG", ""),
    )
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        print(
            f"tag={tag}\nprev={prev}\nbuild={str(changed).lower()}\nversion={stamp>>24}.{(stamp>>16)&255}.{stamp&65535}",
            file=f,
        )
