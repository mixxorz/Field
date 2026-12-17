# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from packaging_src.plan import plan

MAIN = "refs/heads/main"
BRANCH = "refs/heads/preview"
DAY = "2026-12-17"
SHA = "a" * 40
PREVIOUS = "nightly-2026-12-16"


class PlannerTests(unittest.TestCase):
    def test_schedule_and_pinned_dispatch(self):
        for event, requested in [("schedule", ""), ("workflow_dispatch", SHA)]:
            args = (DAY, SHA, event, MAIN, requested)
            self.assertTrue(plan({}, *args)[2])
            self.assertFalse(plan({PREVIOUS: SHA}, *args)[2])
            self.assertTrue(plan({PREVIOUS: "other"}, *args)[2])
            self.assertFalse(plan({"nightly-" + DAY: SHA}, *args)[2])
            with self.assertRaises(ValueError):
                plan({"nightly-" + DAY: "other"}, *args)

    def test_manual_preview_and_rejected_publish(self):
        for ref in (BRANCH, MAIN):
            self.assertTrue(
                plan({PREVIOUS: SHA}, DAY, SHA, "workflow_dispatch", ref, "")[2]
            )
        for ref, requested in [(BRANCH, SHA), (MAIN, SHA[:7]), (MAIN, "b" * 40)]:
            with self.assertRaises(ValueError):
                plan({}, DAY, SHA, "workflow_dispatch", ref, requested)
