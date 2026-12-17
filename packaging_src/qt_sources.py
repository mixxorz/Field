# SPDX-License-Identifier: GPL-3.0-or-later
"""Mirror the exact source tarballs named in the packaged attribution."""

import hashlib
import re
import subprocess
import zipfile
from pathlib import Path


def mirror():
    items = re.findall(
        r"^\* (https://download\.qt\.io/official_releases/\S+\.tar\.xz)\s+SHA-256 `([0-9a-f]{64})`",
        Path("legal/README.md").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if len(items) != 4:
        raise ValueError("Incomplete Qt source manifest")
    with zipfile.ZipFile("Field-Qt-source.zip", "w") as z:
        z.write("legal/README.md")
        for url, digest in items:
            data = subprocess.check_output(
                [
                    "curl",
                    "--proto",
                    "=https",
                    "-fsSL",
                    "--retry",
                    "3",
                    "--max-time",
                    "180",
                    url,
                ]
            )
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Source checksum mismatch: {url}")
            z.writestr(url.split("/")[-1], data)


if __name__ == "__main__":
    mirror()
