# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the actual installed shortcut target's RT_ICON payloads."""

import sys
from pathlib import Path
from struct import unpack_from

import pefile

ico = Path("icons/Field.ico").read_bytes()
expected = set()
for i in range(unpack_from("<H", ico, 4)[0]):
    length, offset = unpack_from("<II", ico, 14 + 16 * i)
    expected.add(ico[offset : offset + length])

with pefile.PE(sys.argv[1]) as exe:
    resources = {
        entry.id: entry.directory for entry in exe.DIRECTORY_ENTRY_RESOURCE.entries
    }
    assert len(resources[14].entries) == 1
    actual = set()
    for icon in resources[3].entries:
        data = icon.directory.entries[0].data.struct
        actual.add(exe.get_data(data.OffsetToData, data.Size))
    assert actual == expected, "Installed application icon differs from Field.ico"
    print(f"Verified all {len(actual)} installed shortcut target icon sizes")
