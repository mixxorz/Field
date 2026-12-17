# SPDX-License-Identifier: GPL-3.0-or-later
import datetime as dt
import os
import unittest
from unittest.mock import patch

from packaging_src import plan

DAY = "2026-12-17"
NOW = dt.datetime.fromisoformat(DAY + "T00:00:00+00:00")
RUN = dict(
    id=1, event="schedule", head_branch="main", head_sha="abc", conclusion="success"
)
JOBS = [
    dict(name=n, conclusion="success")
    for n in (
        "build (windows-2025, windows, win_amd64)",
        "build (macos-15, universal, macosx_14_0_arm64)",
        "verify-mac (macos-15)",
        "verify-mac (macos-15-intel)",
    )
]
MAC = dict(
    name="Field-universal",
    expired=False,
    expires_at="2026-12-18T00:00:00Z",
    digest="sha256:" + "a" * 64,
    size_in_bytes=100,
)
WIN = dict(MAC, name="Field-windows")


@patch.dict(
    os.environ,
    GITHUB_EVENT_NAME="schedule",
    GITHUB_REF="refs/heads/main",
    GITHUB_RUN_ID="3",
    PUBLISH="false",
)
class PlannerTests(unittest.TestCase):
    def builds(self, runs=(RUN,), artifacts=(MAC, WIN), jobs=JOBS):
        def api(path):
            if path.startswith("workflows/"):
                return dict(workflow_runs=runs)
            if path == "runs/2/jobs":
                return dict(jobs=[dict(name="build", conclusion="skipped")])
            return {
                "runs/1/jobs": dict(jobs=jobs),
                "runs/1/artifacts": dict(artifacts=artifacts),
            }[path]

        with patch.object(plan, "api", side_effect=api):
            return plan.plan({"nightly-" + DAY: "abc"}, DAY, "abc", NOW)[2]

    def test_reuse_across_skipped_days(self):
        self.assertFalse(
            self.builds([dict(RUN, id=3, conclusion=None), dict(RUN, id=2), RUN])
        )
        for change in [
            dict(head_sha="other"),
            dict(event="workflow_dispatch"),
            dict(head_branch="test"),
        ]:
            self.assertTrue(self.builds([dict(RUN, **change)]))
        self.assertTrue(self.builds([dict(RUN, conclusion="failure"), RUN]))
        self.assertTrue(self.builds(jobs=JOBS[:-1]))
        self.assertTrue(self.builds([]))

    def test_both_packages_required(self):
        for assets in [[MAC], [WIN], []]:
            self.assertTrue(self.builds(artifacts=assets))
        for change in [
            dict(expired=True),
            dict(expires_at=NOW.isoformat()),
            dict(size_in_bytes=0),
            dict(digest=None),
        ]:
            self.assertTrue(self.builds(artifacts=[MAC, dict(WIN, **change)]))

    def test_lookup_failure_and_mode_isolation(self):
        with patch.object(plan, "api", side_effect=OSError) as api:
            self.assertTrue(plan.plan({}, DAY, "abc", NOW)[2])
            api.assert_called_once()
            api.reset_mock()
            with patch.dict(os.environ, PUBLISH="true"):
                self.assertTrue(plan.plan({}, DAY, "abc", NOW)[2])
                self.assertFalse(
                    plan.plan({"nightly-" + DAY: "abc"}, DAY, "abc", NOW)[2]
                )
            with patch.dict(os.environ, GITHUB_EVENT_NAME="workflow_dispatch"):
                self.assertTrue(
                    plan.plan({"nightly-" + DAY: "other"}, DAY, "abc", NOW)[2]
                )
            api.assert_not_called()
