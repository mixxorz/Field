// The stable MSI link also works on v1 and when GitHub’s API is unavailable.
type Release = {
  tag_name: string;
  draft: boolean;
  prerelease: boolean;
  assets: { name: string; state: string }[];
};

async function preferSetup() {
  const response = await fetch('https://api.github.com/repos/mixxorz/Field/releases/latest', {
    credentials: 'omit',
    referrerPolicy: 'no-referrer',
  });
  if (!response.ok) return;
  const release: Release = await response.json();
  if (release.draft || release.prerelease || !/^v[1-9]\d*$/.test(release.tag_name)
      || !release.assets.some(a => a.name === 'Field-Setup.exe' && a.state === 'uploaded')) return;

  const windows = document.querySelector<HTMLAnchorElement>('a[data-file="Field-x64.msi"]')!;
  windows.href = 'https://github.com/mixxorz/Field/releases/latest/download/Field-Setup.exe';
  windows.setAttribute('aria-label', 'Download Windows stable Setup');
}

async function linkNightly() {
  const index = document.querySelector<HTMLAnchorElement>('#nightly')!;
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

  index.href += '/tag/' + tag;
}

linkNightly().catch(() => { /* Keep the releases index as a fallback. */ });

preferSetup().catch(() => { /* Keep the stable MSI. */ });
