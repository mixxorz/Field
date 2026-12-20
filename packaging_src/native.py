# SPDX-License-Identifier: GPL-3.0-or-later
"""Assemble offline packages from the checked out revision."""

import hashlib, importlib.metadata as md, json, os, pathlib, platform, shutil, subprocess, sys, sysconfig, tempfile, zipfile
from pathlib import Path


def run(*args, **kw):
    subprocess.run(args, check=True, **kw)


def read(*args):
    return subprocess.check_output(args, text=True).strip()


def fuse():
    """Add Intel slices from locked wheels to matching ARM extension paths."""
    root = Path(sysconfig.get_path("platlib"))
    with tempfile.TemporaryDirectory() as tmp:
        run(
            sys.executable,
            "-m",
            "pip",
            "download",
            "--platform",
            "macosx_14_0_x86_64",
            "--only-binary=:all:",
            "--no-deps",
            "--require-hashes",
            "-r",
            "locks/macosx_14_0_x86_64.txt",
            "-d",
            tmp,
        )
        for wheel in Path(tmp).glob("*.whl"):
            if wheel.name.split("-")[0] not in ("cffi", "numpy", "scipy"):
                continue
            with zipfile.ZipFile(wheel) as z:
                for member in z.namelist():
                    if member.endswith((".so", ".dylib")):
                        arm = root / member
                        intel = z.extract(member, tmp)
                        merged = arm.with_suffix(".fat")
                        run("lipo", "-create", arm, intel, "-output", merged)
                        merged.replace(arm)


def audit(bundle):
    files = 0
    for f in bundle.rglob("*"):
        if f.is_symlink() or not f.is_file():
            continue
        with f.open("rb") as inp:
            magic = inp.read(4).hex()
        if magic not in (
            "cafebabe",
            "cafebabf",
            "feedface",
            "cefaedfe",
            "feedfacf",
            "cffaedfe",
        ):
            continue
        if set(read("lipo", "-archs", f).split()) != {"x86_64", "arm64"}:
            raise ValueError(str(f))
        files += 1
    assert files > 50, files
    print("Universal Mach-O files:", files)
    run("codesign", "--verify", "--deep", "--strict", bundle)


def compliance():
    base = Path("build/compliance")
    base.mkdir(parents=True, exist_ok=True)
    sha = read("git", "rev-parse", "HEAD")
    archive = base / "Field-source.zip"
    # Make the matching source identical across OS, Git and zlib versions.
    with zipfile.ZipFile(archive, "w") as z:
        for line in read("git", "ls-tree", "-r", sha).splitlines():
            mode, path = line.split("\t", 1)
            info = zipfile.ZipInfo(path)
            info.create_system = 3
            info.external_attr = int(mode.split()[0], 8) << 16
            z.writestr(info, Path(path).read_bytes())
    with zipfile.ZipFile(archive) as z:
        for path in read("git", "ls-files").splitlines():
            assert z.read(path) == subprocess.check_output(
                ["git", "show", sha + ":" + path]
            ), path
    for file in ("LICENSE", "NOTICE.md", "PROVENANCE.md"):
        shutil.copy(file, base)
    shutil.copytree("legal", base / "legal", dirs_exist_ok=True)
    shutil.copy(
        Path(sys.base_prefix)
        / ("LICENSE.txt" if os.name == "nt" else "lib/python3.12/LICENSE.txt"),
        base / "Python-LICENSE.txt",
    )
    names = []
    for pkg in (
        "numpy",
        "scipy",
        "cffi",
        "pycparser",
        "PySide6_Essentials",
        "shiboken6",
        "sounddevice",
        "PyNaCl",
        "certifi",
        "pyinstaller",
    ):
        dist = md.distribution(pkg)
        names.append(f"{pkg} {dist.version}")
        for src in dist.files:
            if not any(
                k in src.name.lower()
                for k in ("license", "copying", "notice", "copyright", "authors")
            ):
                continue
            if ".." in src.parts or src.suffix in (".py", ".pyc"):
                continue
            to = base / "third-party" / pkg / str(src)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(dist.locate_file(src), to)
    (base / "revision.json").write_text(
        json.dumps(
            dict(
                commit=sha,
                version=os.environ["VERSION"],
                channel="nightly",
                tag=os.environ["RELEASE_TAG"],
                python=platform.python_version(),
                packages=names,
            )
        )
    )
    print("Included exact Field source:", sha)
    Path("out").mkdir(exist_ok=True)
    shutil.copy(archive, "out")
    version = os.environ["VERSION"]
    Path(f"out/Field-version-{version}.txt").write_bytes((sha + "\n").encode("ascii"))


if __name__ == "__main__":
    if sys.argv[1] == "audit":
        audit(Path(sys.argv[2]))
    else:
        if sys.platform == "darwin":
            fuse()
        if sys.platform == "win32":
            import asio

            asio.build()
        compliance()
        run(
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "Field.spec",
            env=dict(os.environ, FIELD_BUNDLE="1"),
        )
        if sys.platform == "win32":
            target = Path("dist/Field/_internal/_sounddevice_data/portaudio-binaries")
            assert list(target.glob("*.dll")) == [target / "libportaudio64bit.dll"]
            shutil.copy("build/libportaudio64bit-asio.dll", target)
        if sys.platform == "darwin":
            app = Path("dist/Field.app")
            audit(app)
            run("ditto", "-c", "-k", "--keepParent", app, "out/Field-universal.zip")
