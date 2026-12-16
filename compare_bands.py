"""GPL-3.0-or-later. Compile OSM's unmodified iterate body and compare Field's port."""

from pathlib import Path
import subprocess, tempfile
import numpy as np
from spectrogram import Spectrogram

root = Path(__file__).resolve().parent
source = (root / "upstream/chart/frequencybasedserieshelper.cpp").read_text()
code = (
    """#include <cmath>
#include <cstdint>
#include <iostream>
#include <iomanip>
#include <functional>
struct Source {
    unsigned rate;
    unsigned frequencyDomainSize() const { return 8192; }
    float frequency(unsigned i) const { return i * rate / 16384.f; }
};
struct FrequencyBasedSeriesHelper {
    Source test;
    const Source* source() const {return &test;}
    void iterate(const unsigned int&, const std::function<void (const unsigned int &)>&,
        const std::function<void(const float&,const float&,const unsigned int&)>&);
};
"""
    + source[
        source.index("void FrequencyBasedSeriesHelper::iterate") : source.rindex(
            "} // namespace"
        )
    ]
    + """
int main() {
    std::cout<<std::setprecision(10);
    for(unsigned rate:{32000,44100,48000,88200,96000,176400,192000}){
        for(unsigned ppo:{1,3,6,12,24,48}){
            unsigned last=0;
            FrequencyBasedSeriesHelper helper{{rate}};
            helper.iterate(ppo,[&](unsigned i){last=i;},[&](float a,float b,unsigned count){
                std::cout<<rate<<" "<<ppo<<" "<<(last-count+1)<<" "<<(a+b)/2<<std::endl;
            });
        }
    }
}
"""
)
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "check.cpp"
    src.write_text(code)
    exe = src.with_suffix(".exe")
    subprocess.run(["c++", "-std=c++17", str(src), "-o", str(exe)], check=True)
    rows = np.loadtxt(subprocess.check_output([str(exe)]).splitlines())
    for rate in np.unique(rows[:, 0]):
        for ppo in np.unique(rows[:, 1]):
            s = Spectrogram(int(rate), int(ppo))
            subset = rows[(rows[:, 0] == rate) & (rows[:, 1] == ppo)]
            np.testing.assert_array_equal(subset[:, 2], s.starts)
            np.testing.assert_allclose(subset[:, 3], s.centers, rtol=1.0e-6)
    print(
        f"PASS: {len(rows)} band starts and center frequencies agree with OSM at 7 rates × 6 resolutions."
    )
