// GitHub's /latest route excludes prereleases. Keep the releases index as
// the no-script and rate-limited fallback, and never link to a partial build.
type Release = {
  tag_name: string;
  draft: boolean;
  prerelease: boolean;
  assets: { name: string; state: string }[];
};

async function linkNightly() {
  const index = document.querySelector<HTMLAnchorElement>('#release')!;
  const links = [...document.querySelectorAll<HTMLAnchorElement>('a[data-file]')];
  const response = await fetch('https://api.github.com/repos/mixxorz/Field/releases?per_page=30', {
    credentials: 'omit',
    referrerPolicy: 'no-referrer',
  });
  if (!response.ok) return;
  const releases: Release[] = await response.json();
  const tag = releases
    .filter(r => !r.draft && r.prerelease && /^nightly-\d{4}-\d{2}-\d{2}$/.test(r.tag_name)
      && links.every(link => r.assets.some(a => a.name === link.dataset.file && a.state === 'uploaded')))
    .map(r => r.tag_name).sort().pop();
  if (!tag) return;

  const root = index.href;
  for (const link of links) link.href = root + '/download/' + tag + '/' + link.dataset.file;
  index.href = root + '/tag/' + tag;
  index.textContent = 'Nightly · ' + tag.slice(8) + '';
}

linkNightly().catch(() => { /* Offline or blocked. Leave the static links intact. */ });
