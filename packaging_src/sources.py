# SPDX-License-Identifier: GPL-3.0-or-later
"""Collect the exact locked crates and their upstream copyright notices."""

import hashlib, json, subprocess, zipfile, shutil
from pathlib import Path

out = Path("out")
out.mkdir(exist_ok=True)
subprocess.run(
    ["git", "archive", "--format=zip", "--output=out/Field-source.zip", "HEAD"],
    check=True,
)
# Check the actual Git archive, which can differ from the working tree.
with zipfile.ZipFile(out / "Field-source.zip") as field:
    pinned = {
        name: digest
        for digest, name in (
            row.split() for row in field.read("upstream.sha256").decode().splitlines()
        )
    }
    inputs = {
        name for name in field.namelist()
        if name.startswith("upstream/") and not name.endswith("/")
    } | {"LICENSE"}
    if inputs != pinned.keys():
        raise ValueError(f"Upstream manifest mismatch: {inputs ^ pinned.keys()}")
    for name, digest in pinned.items():
        if hashlib.sha256(field.read(name)).hexdigest() != digest:
            raise ValueError(f"Archived upstream input changed: {name}")
    for name in (
        "src/dsp/weighting.rs",
        "src/dsp.rs",
        "THIRD_PARTY_NOTICES.md",
        "BUILDING.md",
        "fonts/OFL.txt",
        *(path.as_posix() for path in Path("legal").glob("*.txt")),
    ):
        if field.read(name) != Path(name).read_bytes():
            raise ValueError(f"Archive differs from checkout: {name}")

packages = json.loads(
    subprocess.check_output(["cargo", "metadata", "--locked", "--format-version", "1"])
)["packages"]
notices = out / "notices"
notices.mkdir(exist_ok=True)
with zipfile.ZipFile(out / "Field-Rust-source.zip", "w") as z, (
    notices / "crates.txt"
).open("w", encoding="utf8") as notes:
    for p in packages:
        if not p["source"]:
            continue
        folder = Path(p["manifest_path"]).parent
        archive = (
            folder.parents[2] / "cache" / folder.parent.name / (folder.name + ".crate")
        )
        z.write(archive, archive.name)
        print(folder.name, p["license"], p["repository"], *p["authors"], file=notes)
        for path in folder.iterdir():
            if path.is_file() and path.name.upper().startswith(
                ("LICEN", "NOTICE", "COPYING", "COPYRIGHT", "AUTHORS")
            ):
                dest = notices / folder.name / path.name
                dest.parent.mkdir(exist_ok=True)
                shutil.copyfile(path, dest)
