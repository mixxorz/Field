# Field website

Run `npm ci` and `npm run dev` here with Node 24. Check the production output with
`npm run build` and `npm run preview` at `/Field/`. Only `dist/` is deployed.

In **Settings → Pages → Build and deployment**, set **Source** to **GitHub Actions**.
Merging website or Pages workflow changes into main deploys to
https://mitchel.me/Field/. Run **Field website** manually on main to
retry. Pull requests only build.

The download buttons use GitHub's `releases/latest/download` URLs. Stable
releases keep the same filenames, so new versions need no Pages rebuild or
browser API request. Only the separate nightly link uses the public releases
API. It falls back to the releases list when that API is unavailable.

The icon is the 256 px image in `icons/Field.ico`. The preview is from
a 1280 × 800 macOS capture of Field with Loopback Audio. The silent clip
uses 01:01–01:13 at the original 30 fps (H.264, yuv420p, fast start).
The poster is at 01:08. The RTA, spectrogram, six meters and six-meter
split frames are at 01:26, 01:40, 01:53 and 02:03 respectively. Keep the
original recording private. Only use app-only frames and omit audio.
Field's GPL-3.0-or-later license applies.
