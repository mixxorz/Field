# SPDX-License-Identifier: GPL-3.0-or-later
"""Build an optional clock-preserving Windows ASIO host, never a driver."""

from pathlib import Path
from zipfile import ZipFile
import subprocess
import shutil


def prepare(root):
    with ZipFile("upstream/windows-audio.zip") as archive:
        archive.extractall(root)
    # Field modifications, December 2026. The SDK switched to int32_t, but
    # PortAudio still passes long* and long callbacks. Same ABI on Windows.
    sdk = root / "asiosdk"
    header = sdk / "common/asio.h"
    src = header.read_text()
    assert "typedef int32_t ASIOInt32;" in src
    header.write_text(
        src.replace(
            "typedef int32_t ASIOInt32;",
            "// Field, December 2026: Windows ABI compatibility\nstatic_assert(sizeof(long)==4);\ntypedef long ASIOInt32;",
        )
    )
    pa = root / "portaudio"
    with (pa / "CMakeLists.txt").open("a") as cmake:
        cmake.write(
            '\n# Field, December 2026: SDK now includes host/ and common/ paths\ntarget_include_directories(portaudio PRIVATE "${ASIO_ROOT}")\n'
        )
    source = pa / "src/hostapi/asio/pa_asio.cpp"
    data = source.read_text(encoding="latin1")
    begin = data.index("        bool foundDefaultSampleRate")
    end = data.index("        PA_DEBUG", begin)
    data = (
        data[:begin]
        + """        // Field, December 2026: only advertise the current interface clock.
        bool foundDefaultSampleRate = ASIOGetSampleRate(&deviceInfo->defaultSampleRate) == ASE_OK
            && deviceInfo->defaultSampleRate > 0.;
        if (!foundDefaultSampleRate) deviceInfo->defaultSampleRate = 0.;
"""
        + data[end:]
    )
    begin = data.index("    if (oldRate != sampleRate)")
    end = data.index("\nerror:", begin)
    data = (
        data[:begin]
        + """    // Field, December 2026: never change an interface or network clock.
    if (oldRate != sampleRate) result = paInvalidSampleRate;
"""
        + data[end:]
    )
    # OSM lists the interface even if a channel has no metadata. PortAudio
    # reads the actual selected channel format again at OpenStream. Keep
    # that check strict, including when input channel zero is unavailable.
    begin = data.index("        for( int a=0; a < deviceInfo->maxInputChannels")
    end = data.index("        /* unload the driver */", begin)
    probe = data[begin:end]
    failure = """                result = paUnanticipatedHostError;
                PA_ASIO_SET_LAST_ASIO_ERROR( asioError );
                goto error_unload;"""
    assert probe.count(failure) == 2
    for index in ("a", "b"):
        probe = probe.replace(
            failure,
            f"""                // Field, December 2026: optional discovery metadata.
                asioDeviceInfo->asioChannelInfos[{index}].name[0] = 0;""",
            1,
        )
    data = data[:begin] + probe + data[end:]
    assert "ASIOSetSampleRate(" not in data
    source.write_text(data, encoding="latin1")
    return pa


def build():
    root = Path("build/pa-win").resolve()
    pa = prepare(root)
    out = root / "build"
    subprocess.run(
        [
            "cmake",
            "-S",
            pa,
            "-B",
            out,
            "-A",
            "x64",
            "-DPA_USE_ASIO=ON",
            "-DPA_BUILD_SHARED_LIBS=ON",
        ],
        check=True,
    )
    subprocess.run(
        ["cmake", "--build", out, "--config", "Release", "--target", "portaudio"],
        check=True,
    )
    (dll,) = out.rglob("portaudio.dll")
    shutil.copyfile(dll, "build/libportaudio64bit-asio.dll")


if __name__ == "__main__":
    build()
