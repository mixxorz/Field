"""Create a source-only executable Python archive with license and build files."""

import zipapp
from pathlib import Path

root = Path(__file__).resolve().parent
zipapp.create_archive(
    root,
    root.parent / "Field.pyz",
    interpreter="/usr/bin/env python3",
    main="field:main",
    compressed=True,
    filter=lambda path: path.parts[0] in ("upstream", "locks", "icons", "fonts")
    and "__pycache__" not in path.parts
    and path.suffix != ".png"
    or (
        len(path.parts) == 1
        and (
            path.suffix in {".py", ".spec", ".md", ".txt", ".command", ".cmd"}
            or path.name in ("LICENSE", "upstream.sha256")
        )
    ),
)
