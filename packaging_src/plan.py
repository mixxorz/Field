# SPDX-License-Identifier: GPL-3.0-or-later
import datetime as dt, json, os, re, subprocess


def decide(tags, day, sha):
    current = "nightly-" + day
    if current in tags and tags[current] != sha:
        raise ValueError("Refusing to move existing " + current)
    previous = max(
        (t for t in tags if re.fullmatch(r"nightly-\d{4}-\d\d-\d\d", t)), default=""
    )
    return current, previous, current not in tags and tags.get(previous) != sha


def api(path):
    return json.loads(
        subprocess.check_output(
            ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/{path}"],
            timeout=10,
        )
    )


def reusable(sha, now):
    # Seven-day retention. Look past successful no-op days, never a failed build.
    runs = api(
        f"workflows/nightly.yml/runs?event=schedule&branch=main&head_sha={sha}&per_page=10"
    )
    for run in runs["workflow_runs"]:
        if (
            str(run["id"]) == os.environ["GITHUB_RUN_ID"]
            or run["head_sha"] != sha
            or run["event"] != "schedule"
            or run["head_branch"] != "main"
        ):
            continue
        if run["conclusion"] != "success":
            return False
        path = f"runs/{int(run['id'])}"
        jobs = {j["name"]: j["conclusion"] for j in api(path + "/jobs")["jobs"]}
        builds = [v for k, v in jobs.items() if k == "build" or k.startswith("build (")]
        if builds and set(builds) == {"skipped"}:
            continue
        if not all(
            jobs.get(name) == "success"
            for name in (
                "build (windows-2025, windows, win_amd64)",
                "build (macos-15, universal, macosx_14_0_arm64)",
                "verify-mac (macos-15)",
                "verify-mac (macos-15-intel)",
            )
        ):
            return False
        valid = {
            a["name"]
            for a in api(path + "/artifacts")["artifacts"]
            if a["expired"] is False
            and dt.datetime.fromisoformat(a["expires_at"]) > now
            and a["size_in_bytes"] > 0
            and re.fullmatch("sha256:[0-9a-f]{64}", a["digest"])
        }
        return {"Field-windows", "Field-universal"} <= valid
    return False


def plan(tags, day, sha, now):
    if (
        os.getenv("GITHUB_EVENT_NAME") != "schedule"
        or os.getenv("GITHUB_REF") != "refs/heads/main"
    ):
        return decide({}, day, sha)
    if os.getenv("PUBLISH") == "true":
        return decide(tags, day, sha)
    try:
        if reusable(sha, now):
            print("Skipping unchanged nightly with both verified packages available.")
            return "nightly-" + day, "", False
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        print("::warning::Unable to verify nightly history. Building fresh packages.")
    return decide({}, day, sha)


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
    tag, prev, changed = plan(tags, day, os.environ["GITHUB_SHA"], now)
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        print(
            f"tag={tag}\nprev={prev}\nbuild={str(changed).lower()}\nversion={stamp>>24}.{(stamp>>16)&255}.{stamp&65535}",
            file=f,
        )
