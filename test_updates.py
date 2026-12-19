# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib, io, json, shutil, unittest
from unittest.mock import patch
from nacl.signing import SigningKey
from nacl.exceptions import BadSignatureError
import updates, field
from packaging_src.plan import decide
from test_field import app, wait_input
from PySide6.QtTest import QTest


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.feed = [
            dict(
                tag_name="nightly-2026-12-04",
                draft=False,
                prerelease=True,
                body="Changes",
                assets=[
                    dict(name="Field-x64.msi", size=4),
                    dict(name="Field-version-12.3.4.txt"),
                ],
            )
        ]
        self.offer = updates.select(self.feed, "nightly", "nightly-2026-12-01", "win32")
        self.sk = SigningKey.generate()
        self.pk = bytes(self.sk.verify_key)
        msg = self.offer.message(hashlib.sha256(b"good").hexdigest())
        self.sig = self.sk.sign(msg).signature

    def fetch(self, url):
        return io.BytesIO(self.sig if url.endswith(".sig") else b"good")

    def test_schedule(self):
        self.assertTrue(decide({}, "2026-02-01", "a")[2])
        for day in ("01", "02"):
            self.assertFalse(
                decide({"nightly-2026-02-01": "a"}, "2026-02-" + day, "a")[2]
            )
        with self.assertRaises(ValueError):
            decide({"nightly-2026-02-01": "b"}, "2026-02-01", "a")

    def test_route(self):
        for channel, installed, system in [
            ("stable", "v1", "win32"),
            ("nightly", self.offer.tag, "win32"),
            ("nightly", "nightly-2026-12-05", "win32"),
            ("nightly", "nightly-2026-12-01", "darwin"),
        ]:
            self.assertIsNone(updates.select(self.feed, channel, installed, system))
        self.feed[0].update(tag_name="v2", prerelease=False)
        self.assertEqual(
            updates.check(
                "stable",
                "v1",
                "win32",
                lambda _: io.BytesIO(json.dumps(self.feed[0]).encode()),
            ).tag,
            "v2",
        )
        self.assertIsNone(
            updates.select(self.feed, "stable", "nightly-2026-12-01", "win32", "12.3.4")
        )
        self.assertIsNotNone(
            updates.select(self.feed, "stable", "nightly-2026-12-01", "win32", "12.3.3")
        )
        self.feed[0]["draft"] = True
        self.assertIsNone(updates.select(self.feed, "stable", "v1", "win32"))

    def test_signature(self):
        with self.assertRaises(ValueError):
            updates.download(self.offer, print, None, self.fetch)
        progress = []
        s = updates.download(self.offer, progress.append, self.pk, self.fetch)
        self.addCleanup(shutil.rmtree, s.path.parent)
        self.assertEqual(progress, [100])
        s.path.write_bytes(b"evil")
        with self.assertRaises(BadSignatureError):
            s.verify(self.pk)
        with self.assertRaises(BadSignatureError):
            updates.download(
                self.offer,
                progress.append,
                bytes(SigningKey.generate().verify_key),
                self.fetch,
            )
        for payload in [b"123", b"other", b"evil"]:
            with self.assertRaises((BadSignatureError, ValueError)):
                updates.download(
                    self.offer,
                    progress.append,
                    self.pk,
                    lambda url: io.BytesIO(
                        self.sig if url.endswith(".sig") else payload
                    ),
                )

    def test_ui_recording_and_handoff(self):
        w = field.Field(True)
        self.addCleanup(w.close)
        w.show()
        w.updateAction.trigger()
        d = w.updater
        self.assertTrue(d.isVisible())
        d.channel = "nightly"
        d.checked(self.offer)
        self.assertIn("disabled", d.detail.text())
        download = updates.download
        with patch.object(updates, "TRUSTED_KEY", self.pk), patch.object(
            updates, "download", side_effect=lambda *args: download(*args, self.fetch)
        ), patch.object(updates, "handoff") as launch, patch.object(
            field.QMessageBox, "question", return_value=field.QMessageBox.Yes
        ):
            d.checked(self.offer)
            d.primary.click()
            for _ in range(200):
                if not d.busy:
                    break
                QTest.qWait(10)
            self.assertEqual(d.primary.text(), "Install & Restart")
            self.addCleanup(shutil.rmtree, d.stage.path.parent)
            d.primary.click()
            self.assertIn("stop measurement", d.detail.text())
            w.stop()
            wait_input(w)
            with patch.object(w, "log", object()):
                d.primary.click()
            with patch.object(
                field.QMessageBox, "question", return_value=field.QMessageBox.Cancel
            ):
                d.primary.click()
            self.assertFalse(d.busy)
            with patch.object(w, "log", object()):
                d.install("verified")
            launch.assert_not_called()
            d.primary.click()
            for _ in range(100):
                if launch.called:
                    break
                QTest.qWait(10)
            launch.assert_called_once()

    def test_modeless_check(self):
        w = field.Field(False)
        self.addCleanup(w.close)
        d = w.updater
        d.meta = {"channel": "nightly"}
        with patch.object(
            updates, "check", side_effect=[ValueError("offline"), self.offer]
        ):
            w.updateAction.trigger()
            for expected in ("Retry", "Check Again"):
                for _ in range(100):
                    if not d.busy:
                        break
                    QTest.qWait(10)
                self.assertEqual(d.primary.text(), expected)
                if expected == "Retry":
                    d.primary.click()
            self.assertIn("Changes", d.notes.toPlainText())
            app.processEvents()
            self.assertGreaterEqual(d.notes.viewport().height(), 100)
