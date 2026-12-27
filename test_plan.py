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

    def test_manual_test_release_is_distinct_and_pinned(self):
        tags = {"nightly-" + DAY: "original"}
        dispatch = "workflow_dispatch"
        self.assertEqual(
            plan(tags, DAY, SHA, dispatch, MAIN, SHA, True),
            ("test-2026-12-17-aaaaaaaaaaaa", "nightly-" + DAY, True),
        )
        for event, ref, requested in [
            ("schedule", MAIN, SHA),
            (dispatch, MAIN, ""),
            (dispatch, MAIN, SHA[:12]),
            (dispatch, BRANCH, SHA),
        ]:
            with self.assertRaises(ValueError):
                plan(tags, DAY, SHA, event, ref, requested, True)
        with self.assertRaises(ValueError):
            plan(tags, DAY, SHA, "schedule", MAIN, "")

    def test_stable_dispatch(self):
        args = (DAY, SHA, "workflow_dispatch")
        self.assertEqual(plan({PREVIOUS: SHA}, *args, MAIN, SHA, False, "v1"), ("v1", "", True))
        for ref, pin, test, tag in [
            (BRANCH, SHA, False, "v1"),
            (MAIN, "", False, "v1"),
            (MAIN, "b" * 40, False, "v1"),
            (MAIN, SHA, True, "v1"),
            (MAIN, SHA, False, "v1.0.0"),
            (MAIN, SHA, False, "v0"),
            (MAIN, SHA, False, "v01"),
        ]:
            with self.assertRaises(ValueError):
                plan({}, *args, ref, pin, test, tag)
        with self.assertRaises(ValueError):
            plan({}, DAY, SHA, "schedule", MAIN, SHA, False, "v1")
