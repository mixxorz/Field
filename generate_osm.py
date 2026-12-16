"""Rebuild the runtime section table from the unmodified OSM source. GPL-3.0-or-later."""

from pathlib import Path
import subprocess, tempfile, hashlib, sys, ast, math

root = Path(__file__).resolve().parent
src = root / "upstream"
for line in (root / "upstream.sha256").read_text().splitlines():
    expected, name = line.split()
    if hashlib.sha256((root / name).read_bytes()).hexdigest() != expected:
        raise ValueError(name)
header = (src / "weighting.h").read_text()
source = (src / "weighting.cpp").read_text()
# Extract the upstream constants, nested filter declaration, constructor and calculate().
# Exclude UI dependencies. Retain double precision to avoid low-frequency cancellation.
prefix = header[
    header.index("constexpr static const double F1") : header.index(
        "Weighting(Curve curve"
    )
]
nested = header[header.index("struct WeghtingFilter") : header.index("} m_filter1")]
body = source[source.index("Weighting::WeghtingFilter::WeghtingFilter") :]
adapter = (
    """#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <iomanip>
namespace math { struct BiQuad { std::array<double,3> m_x,m_y,m_a,m_b; }; }
struct Weighting {
"""
    + prefix
    + nested
    + """}; };
"""
    + body
    + """
int main(){
 using W=Weighting; using F=W::WeghtingFilter;
 std::cout<<std::setprecision(17);
 for(auto rate:{32000,44100,48000,88200,96000,176400,192000}){
   std::cout<<rate<<":[";
   for(auto section:{F(W::F1,F::TimeExponential,W::F4),F(W::F4,F::TimeExponential,W::F4),F(W::F2),F(W::F3)}){
     section.calculate(rate); std::cout<<"[";
     for(double v:section.m_b)std::cout<<v<<",";
     for(double v:section.m_a)std::cout<<v<<",";
     std::cout<<"],";
   }
   std::cout<<"],"<<std::endl;
 }
}
"""
)
with tempfile.TemporaryDirectory() as temp:
    path = Path(temp) / "sections.cpp"
    path.write_text(adapter)
    exe = path.with_suffix(".exe")
    subprocess.run(["c++", "-std=c++17", str(path), "-o", str(exe)], check=True)
    table = ast.literal_eval("{" + subprocess.check_output([str(exe)]).decode() + "}")
    out = root / "osm_sections.py"
    if "--check" in sys.argv:
        from osm_sections import sections

        assert table.keys() == sections.keys()
        for r in table:
            for a, b in zip(table[r], sections[r], strict=True):
                assert all(
                    math.isclose(i, j, rel_tol=1e-13) for i, j in zip(a, b, strict=True)
                )
        print(
            "Matched source hashes, GPL license, 7 rates and 28 compiled OSM sections"
        )
    else:
        out.write_text(
            "# GPL-3.0-or-later, generated from weighting.cpp (C) 2022 Pavel Smokotnin\nsections = "
            + repr(table)
            + "\n"
        )
