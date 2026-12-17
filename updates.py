# SPDX-License-Identifier: GPL-3.0-or-later
"""Field update policy. GitHub metadata is informational, never launch authority."""

from __future__ import annotations

import hashlib, json, os, re, shutil, subprocess, sys, tempfile, urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import ssl, certifi
from nacl.signing import VerifyKey

REPO = "https://github.com/mixxorz/Field"
INDEX = "https://api.github.com/repos/mixxorz/Field/releases?per_page=100"
# Only configure by code review. Never accept keys from a feed or preferences.
TRUSTED_KEY = None
LIMIT = 650 * 1024 * 1024


def rank(tag, channel):
    if channel == "nightly" and re.fullmatch(r"nightly-\d{4}-\d\d-\d\d", tag):
        return date.fromisoformat(tag[8:]).toordinal()
    if channel == "stable" and re.fullmatch(r"v[1-9][0-9]{0,8}", tag):
        return int(tag[1:])
    raise ValueError("Wrong channel or malformed version")


@dataclass(frozen=True)
class Offer:
    tag: str
    channel: str
    asset: str
    notes: str
    size: int
    version: str

    @property
    def url(self):
        return f"{REPO}/releases/download/{self.tag}/{self.asset}"

    def message(self, digest):
        return f"Field-v1\n{self.channel}\n{self.tag}\n{self.asset}\n{self.version}\n{self.size}\n{digest}\n".encode(
            "ascii"
        )


def version(text):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", text):
        raise ValueError("Invalid version")
    result = tuple(map(int, text.split(".")))
    if any(i > limit for i, limit in zip(result, (255, 255, 65535))):
        raise ValueError("Invalid MSI version")
    return result


def select(entries, channel, installed, system, current="0.0.0"):
    asset = {"win32": "Field-x64.msi", "darwin": "Field-universal.zip"}.get(system)
    if not asset:
        raise ValueError("Install a Windows or macOS package to enable updates.")
    best = None
    minimum = version(current)
    floor = (
        rank(installed, channel)
        if installed.startswith("nightly-" if channel == "nightly" else "v")
        else 0
    )
    for release in entries:
        if release.get("draft") or release.get("prerelease") is not (
            channel == "nightly"
        ):
            continue
        tag = release["tag_name"]
        try:
            value = rank(tag, channel)
        except ValueError:
            continue
        markers = [
            m[1]
            for x in release["assets"]
            if (m := re.fullmatch(r"Field-version-([0-9.]+)\.txt", x["name"]))
        ]
        if len(markers) != 1 or value <= floor:
            continue
        build = version(markers[0])
        if build <= minimum:
            continue
        targets = [x for x in release["assets"] if x["name"] == asset]
        if len(targets) != 1:
            continue
        size = targets[0]["size"]
        if type(size) is not int or not 0 < size <= LIMIT:
            raise ValueError("Invalid update size")
        best = Offer(
            tag, channel, asset, (release.get("body") or "")[:8000], size, markers[0]
        )
        minimum = build
    return best


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.netloc not in {
            "github.com",
            "release-assets.githubusercontent.com",
            "objects.githubusercontent.com",
            "api.github.com",
        }:
            raise ValueError("Unexpected release redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_url(url):
    return urllib.request.build_opener(
        SafeRedirect,
        urllib.request.HTTPSHandler(
            context=ssl.create_default_context(cafile=certifi.where())
        ),
    ).open(
        urllib.request.Request(url, headers={"User-Agent": "Field-Desktop"}), timeout=25
    )


def check(channel, installed, system=sys.platform, fetch=open_url, current="0.0.0"):
    url = INDEX if channel == "nightly" else INDEX.split("?")[0] + "/latest"
    try:
        with fetch(url) as resp:
            payload = resp.read(4_000_001)
    except urllib.error.HTTPError as e:
        if channel == "stable" and e.code == 404:
            return None
        raise
    if len(payload) > 4_000_000:
        raise ValueError("Release list too large")
    entries = json.loads(payload)
    return select(
        entries if channel == "nightly" else [entries],
        channel,
        installed,
        system,
        current,
    )


@dataclass(frozen=True)
class Staged:
    offer: Offer
    path: Path
    signature: bytes

    def verify(self, key):
        if not key:
            raise ValueError("No trusted Field signing key")
        if self.path.is_symlink() or self.path.stat().st_size != self.offer.size:
            raise ValueError("Changed installer")
        with self.path.open("rb") as fp:
            digest = hashlib.file_digest(fp, "sha256").hexdigest()
        VerifyKey(key).verify(self.offer.message(digest), self.signature)
        return digest


def download(offer, progress, key, fetch=open_url):
    if not key:
        raise ValueError("No trusted Field signing key")
    with fetch(offer.url + ".sig") as resp:
        signature = resp.read(65)
    if len(signature) != 64:
        raise ValueError("Invalid signature")
    directory = Path(tempfile.mkdtemp(prefix="Field-update-"))
    try:
        partial = directory / "partial"
        total = 0
        with fetch(offer.url) as resp, partial.open("xb") as fp:
            while block := resp.read(512 * 1024):
                total += len(block)
                if total > offer.size:
                    raise ValueError("Oversized installer")
                fp.write(block)
                progress(total * 100 // offer.size)
        staged = Staged(offer, partial, signature)
        staged.verify(key)
        return Staged(offer, partial.rename(directory / offer.asset), signature)
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise


# The native helper waits for shutdown, checks the same bytes again and never
# forces an OS reboot. No feed text is interpolated into a shell command.
WINDOWS = r"""
$ErrorActionPreference='Stop'
try {
    Wait-Process -Id $env:FIELD_PID -Timeout 120 -ErrorAction SilentlyContinue
    if (Get-Process -Id $env:FIELD_PID -ErrorAction SilentlyContinue) { throw 'Field still running' }
    if ((Get-FileHash -LiteralPath $env:FIELD_PACKAGE).Hash -ne $env:FIELD_HASH) {throw 'Package changed'}
    $p=Start-Process "$env:SystemRoot\System32\msiexec.exe" -ArgumentList @('/i',('"' + $env:FIELD_PACKAGE + '"'),'/passive','/norestart') -Wait -PassThru
    if ($p.ExitCode -ne 0) {throw "Windows Installer returned $($p.ExitCode)"}
    Start-Process -FilePath $env:FIELD_EXE
} catch {
    Add-Type -AssemblyName PresentationFramework
    [Windows.MessageBox]::Show("Update failed. Reopen Field and retry. $_")
    exit 1
}
"""
MAC = r"""
set -eu
trap 'osascript -e "display alert \"Field update failed. Reopen Field and retry.\""' EXIT
for i in $(seq 1 120); do kill -0 "$FIELD_PID" 2>/dev/null || break; sleep 1; done
if kill -0 "$FIELD_PID" 2>/dev/null; then exit 1; fi
test "$(/usr/bin/shasum -a 256 "$FIELD_PACKAGE" | cut -c1-64)" = "$FIELD_HASH"
stage=$(mktemp -d "$(dirname "$FIELD_APP")/.field.XXXXXX")
/usr/bin/ditto -x -k "$FIELD_PACKAGE" "$stage"
/usr/bin/codesign --verify --strict --deep "$stage/Field.app"
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$stage/Field.app/Contents/Info.plist")" = audio.field.analyzer
mv "$FIELD_APP" "$stage/previous.app"
if ! mv "$stage/Field.app" "$FIELD_APP" || ! /usr/bin/open "$FIELD_APP"; then
    if test -e "$FIELD_APP"; then mv "$FIELD_APP" "$stage/failed.app"; fi
    mv "$stage/previous.app" "$FIELD_APP"
    exit 1
fi
trap - EXIT
"""


def handoff(stage, digest):
    exe = Path(sys.executable).resolve()
    env = dict(
        os.environ,
        FIELD_PACKAGE=str(stage.path),
        FIELD_PID=str(os.getpid()),
        FIELD_HASH=digest,
        FIELD_EXE=str(exe),
    )
    if sys.platform == "win32":
        shell = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        subprocess.Popen(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", WINDOWS],
            env=env,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_NO_WINDOW,
            cwd=stage.path.parent,
        )
    elif sys.platform == "darwin":
        app = exe.parents[2]
        if app.name != "Field.app" or not os.access(app.parent, os.W_OK):
            raise ValueError("Move Field.app to a writable Applications folder first.")
        env.update(FIELD_APP=str(app), PATH="/usr/bin:/bin:/usr/sbin:/sbin")
        subprocess.Popen(
            ["/bin/sh", "-c", MAC],
            env=env,
            cwd=stage.path.parent,
            start_new_session=True,
        )
    else:
        raise ValueError("Unsupported platform")
