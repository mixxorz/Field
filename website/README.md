# Field website

Run `npm ci` and `npm run dev` here with Node 24. Check the production output with
`npm run build` and `npm run preview` at `/Field/`. Only `dist/` is deployed.

In **Settings → Pages → Build and deployment**, set **Source** to **GitHub Actions**.
Merging website or Pages workflow changes into main deploys to
https://mixxorz.github.io/Field/. Run **Field website** manually on main to
retry. Pull requests only build.

The download buttons use GitHub's public releases API in the browser to find
the newest dated nightly with both installers. They link to the public release
list when scripts are disabled or GitHub is unavailable or rate limited.
No credentials or build-time release fetch are needed.

The icon is the 256 px image in `icons/Field.ico`. The four screenshots are macOS
captures from Field's Rust build at 5ef20dd (same app tree as 57d0ef0),
using synthetic input and the simulated session fixture. Replace them only
with public demo data. The silent 12-second video and poster show the same Rust
code running with `--demo` in a 1016 × 634 Linux window. Capture the app
window alone and export H.264 MP4 with yuv420p and fast start. Field's GPL-3.0-or-later license applies.
