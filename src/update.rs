// SPDX-License-Identifier: GPL-3.0-or-later
use anyhow::{Context, Result, bail, ensure};
use crossbeam_channel::{Receiver, unbounded};
use ed25519_dalek::{Signature, VerifyingKey};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    fs::File,
    io::{Read, Write},
    time::{Duration, Instant},
};
pub const KEY: Option<[u8; 32]> = None;
pub const TAG: Option<&str> = option_env!("FIELD_TAG");
const INDEX: &str = "https://api.github.com/repos/mixxorz/Field/releases";
const MAX: u64 = 650 * 1024 * 1024;
#[derive(Clone, Debug)]
pub struct Offer {
    pub tag: String,
    nightly: bool,
    asset: String,
    pub notes: String,
    size: u64,
    version: String,
}
fn version(v: &str) -> Result<[u32; 3]> {
    let mut ns = [0; 3];
    let mut iter = v.split('.');
    for (i, limit) in [255, 255, 65535].into_iter().enumerate() {
        let s = iter.next().context("Invalid version")?;
        ns[i] = s.parse()?;
        ensure!(ns[i] <= limit && ns[i].to_string() == s, "Invalid version")
    }
    ensure!(iter.next().is_none(), "Invalid version");
    Ok(ns)
}
fn rank(tag: &str, nightly: bool) -> Option<u32> {
    if nightly {
        let s = tag.strip_prefix("nightly-")?;
        let d = chrono::NaiveDate::parse_from_str(s, "%Y-%m-%d").ok()?;
        if d.to_string() != s {
            return None;
        }
        Some(chrono::Datelike::num_days_from_ce(&d) as u32)
    } else {
        let s = tag.strip_prefix('v')?;
        let i = s.parse::<u32>().ok()?;
        (i > 0 && s.len() <= 9 && i.to_string() == s).then_some(i)
    }
}
fn select(
    entries: &[Value],
    nightly: bool,
    installed: &str,
    current: &str,
    asset: &str,
) -> Result<Option<Offer>> {
    let floor = rank(installed, nightly).unwrap_or(0);
    let mut best = None;
    let mut min = version(current)?;
    for r in entries {
        if r["draft"] != false || r["prerelease"] != nightly {
            continue;
        }
        let Some(tag) = r["tag_name"].as_str() else {
            continue;
        };
        if rank(tag, nightly).unwrap_or(0) <= floor {
            continue;
        }
        let Some(assets) = r["assets"].as_array() else {
            continue;
        };
        let markers = assets
            .iter()
            .filter_map(|a| {
                a["name"]
                    .as_str()?
                    .strip_prefix("Field-version-")?
                    .strip_suffix(".txt")
            })
            .collect::<Vec<_>>();
        let hits = assets
            .iter()
            .filter(|a| a["name"] == asset)
            .collect::<Vec<_>>();
        if let ([marker], [target]) = (markers.as_slice(), hits.as_slice()) {
            let build = version(marker)?;
            if build <= min {
                continue;
            }
            min = build;
            let size = target["size"].as_u64().context("Missing size")?;
            ensure!((1..=MAX).contains(&size), "Invalid package size");
            best = Some(Offer {
                tag: tag.into(),
                nightly,
                asset: asset.into(),
                size,
                notes: r["body"]
                    .as_str()
                    .unwrap_or("")
                    .chars()
                    .take(8000)
                    .collect(),
                version: marker.to_string(),
            })
        }
    }
    Ok(best)
}
fn fetch(mut url: String) -> Result<ureq::Body> {
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .https_only(true)
        .max_redirects(0)
        .max_redirects_will_error(false)
        .timeout_global(Some(Duration::from_secs(25)))
        .build()
        .into();
    for _ in 0..6 {
        let uri = url.parse::<ureq::http::Uri>()?;
        ensure!(
            uri.scheme_str() == Some("https")
                && matches!(
                    uri.authority().map(|v| v.as_str()),
                    Some(
                        "github.com"
                            | "api.github.com"
                            | "objects.githubusercontent.com"
                            | "release-assets.githubusercontent.com"
                    )
                ),
            "Unexpected redirect"
        );
        let r = agent
            .get(&url)
            .header("User-Agent", "Field-Desktop")
            .call()?;
        if r.status().is_success() {
            return Ok(r.into_body());
        }
        ensure!(r.status().is_redirection(), "Invalid response");
        url = r
            .headers()
            .get("location")
            .context("Missing redirect")?
            .to_str()?
            .into()
    }
    bail!("Too many redirects")
}
#[cfg(any(windows, test))]
fn channel(nightly: bool) -> &'static str {
    if nightly {
        "win-x64-nightly"
    } else {
        "win-x64"
    }
}

#[cfg(any(windows, test))]
fn windows_asset(o: &Offer) -> String {
    format!(
        "audio.field.analyzer-{}-{}-full.nupkg",
        o.version,
        channel(o.nightly)
    )
}

fn check(nightly: bool) -> Result<Option<Offer>> {
    let installed = TAG.context("Install a packaged build to enable checks")?;
    let url = format!(
        "{INDEX}{}",
        if nightly { "?per_page=100" } else { "/latest" }
    );
    let mut b = match fetch(url) {
        Err(e)
            if !nightly
                && matches!(
                    e.downcast_ref::<ureq::Error>(),
                    Some(ureq::Error::StatusCode(404))
                ) =>
        {
            return Ok(None);
        }
        r => r?,
    };
    let v: Value = serde_json::from_slice(&b.with_config().limit(4000000).read_to_vec()?)?;
    let entries = if nightly {
        v.as_array().context("Invalid feed")?
    } else {
        std::slice::from_ref(&v)
    };
    #[cfg(not(windows))]
    return select(
        entries,
        nightly,
        installed,
        crate::VERSION,
        "Field-universal.zip",
    );
    #[cfg(windows)]
    select_windows(entries, nightly, installed, crate::VERSION)
}

#[cfg(any(windows, test))]
fn select_windows(
    entries: &[Value],
    nightly: bool,
    installed: &str,
    current: &str,
) -> Result<Option<Offer>> {
    // Pin both feed and payload to the same eligible GitHub release.
    let feed = format!("releases.{}.json", channel(nightly));
    let Some(mut o) = select(entries, nightly, installed, current, &feed)? else {
        return Ok(None);
    };
    o.asset = windows_asset(&o);
    let listing = entries
        .iter()
        .find(|r| r["tag_name"] == o.tag)
        .context("Release missing")?;
    let assets = listing["assets"].as_array().context("No assets")?;
    o.size = assets
        .iter()
        .find(|a| a["name"] == o.asset)
        .and_then(|a| a["size"].as_u64())
        .context("Missing Windows update")?;
    ensure!((1..=MAX).contains(&o.size), "Invalid package size");
    Ok(Some(o))
}
pub struct Stage {
    dir: tempfile::TempDir,
    offer: Offer,
    sig: Signature,
}
impl Stage {
    fn verify(&self, key: [u8; 32]) -> Result<String> {
        let o = &self.offer;
        let p = self.dir.path().join(&o.asset);
        ensure!(
            !p.is_symlink() && p.metadata()?.len() == o.size,
            "Changed package"
        );
        let mut hash = Sha256::new();
        std::io::copy(&mut File::open(p)?, &mut hash)?;
        let digest = format!("{:x}", hash.finalize());
        let msg = format!(
            "Field-v1\n{}\n{}\n{}\n{}\n{}\n{digest}\n",
            if o.nightly { "nightly" } else { "stable" },
            o.tag,
            o.asset,
            o.version,
            o.size
        );
        VerifyingKey::from_bytes(&key)?.verify_strict(msg.as_bytes(), &self.sig)?;
        Ok(digest)
    }
    pub fn install(self, nightly: bool) -> Result<()> {
        ensure!(self.offer.nightly == nightly, "Check channel again");
        let digest = self.verify(KEY.context("No trusted key")?)?;
        #[cfg(windows)]
        return self.apply_windows(&digest, vec![]);
        #[cfg(not(windows))]
        {
            let exe = std::env::current_exe()?;
            let app = exe.ancestors().nth(3).context("No application bundle")?;
            ensure!(
                cfg!(target_os = "macos") && app.ends_with("Field.app"),
                "Not a Mac bundle"
            );
            std::process::Command::new("/bin/sh")
                .args(["-c", include_str!("install.sh")])
                .env("FIELD_APP", app)
                .current_dir(self.dir.path())
                .env("FIELD_PACKAGE", self.dir.path().join(self.offer.asset))
                .env("FIELD_PID", std::process::id().to_string())
                .env("FIELD_HASH", digest)
                .env("FIELD_EXE", exe)
                .spawn()?;
            let _ = self.dir.keep();
            Ok(())
        }
    }

    // Use Velopack's local source only after authenticating the full package.
    // GitHub hashes and unsigned feed metadata alone cannot authorize installation.
    #[cfg(windows)]
    fn apply_windows(&self, digest: &str, args: Vec<String>) -> Result<()> {
        use velopack::{UpdateCheck, UpdateManager, UpdateOptions, locator, sources::FileSource};
        let o = &self.offer;
        let manager = UpdateManager::new(
            FileSource::new(self.dir.path()),
            Some(UpdateOptions {
                ExplicitChannel: Some(channel(o.nightly).into()),
                AllowVersionDowngrade: false,
                ..Default::default()
            }),
            None,
        )?;
        let UpdateCheck::UpdateAvailable(info) = manager.check_for_updates()? else {
            bail!("No newer Windows package")
        };
        let asset = &info.TargetFullRelease;
        ensure!(
            manager.get_app_id() == "audio.field.analyzer"
                && asset.PackageId == manager.get_app_id()
                && asset.Version == o.version
                && asset.FileName == windows_asset(o)
                && asset.FileName == o.asset
                && asset.Size == o.size
                && asset.SHA256.eq_ignore_ascii_case(digest)
                && info.DeltasToTarget.is_empty(),
            "Windows feed does not match signed package"
        );
        manager.download_updates(&info, None)?;
        // Velopack may reuse an existing cache file. Check the actual handoff bytes too.
        let path = locator::auto_locate_app_manifest(locator::LocationContext::FromCurrentExe)?
            .get_packages_dir()
            .join(&asset.FileName);
        let mut hash = Sha256::new();
        ensure!(
            !path.is_symlink()
                && std::io::copy(&mut File::open(path)?, &mut hash)? == o.size
                && format!("{:x}", hash.finalize()) == digest,
            "Changed cached package"
        );
        manager.wait_exit_then_apply_updates(*info, false, true, args)?;
        Ok(())
    }
}
enum Event {
    Checked(Option<Offer>),
    Progress(u64),
    Ready(Stage),
}
pub struct Updates {
    pub status: String,
    pub offer: Option<Offer>,
    pub stage: Option<Stage>,
    pub nightly: bool,
    rx: Option<Receiver<Result<Event>>>,
    next: Instant,
}
fn nightly_channel(p: &Value, tag: Option<&str>) -> bool {
    match p["updateChannel"].as_str() {
        Some(channel) => channel == "nightly",
        None => tag.and_then(|t| rank(t, false)).is_none(),
    }
}
impl Updates {
    pub fn new(p: &Value) -> Self {
        Self {
            status: if TAG.is_some() {
                "Check for Updates"
            } else {
                "Install a packaged build to enable checks"
            }
            .into(),
            offer: None,
            stage: None,
            nightly: nightly_channel(p, TAG),
            rx: None,
            next: Instant::now() + Duration::from_secs(2),
        }
    }
    pub fn available(&self) -> bool {
        self.offer.is_some() || self.stage.is_some()
    }
    pub fn busy(&self) -> bool {
        self.rx.is_some()
    }
    pub fn start(&mut self, download: bool) {
        if self.busy() || TAG.is_none() {
            return;
        }
        self.next = Instant::now() + Duration::from_secs(21600);
        let (tx, rx) = unbounded();
        self.rx = Some(rx);
        self.stage = None;
        let offer = self.offer.take();
        let nightly = self.nightly;
        self.status = if download {
            "Downloading…"
        } else {
            "Checking… "
        }
        .into();
        std::thread::spawn(move || {
            let _ = tx.send((|| -> Result<Event> {
                if !download {
                    return check(nightly).map(Event::Checked);
                }
                let key = KEY.context("No trusted key")?;
                let o = offer.context("Check for updates first")?;
                let url = format!(
                    "https://github.com/mixxorz/Field/releases/download/{}/{}",
                    o.tag, o.asset
                );
                let sig = Signature::from_slice(
                    &fetch(format!("{url}.sig"))?
                        .with_config()
                        .limit(64)
                        .read_to_vec()?,
                )?;
                let dir = tempfile::tempdir()?;
                #[cfg(windows)]
                {
                    let feed = format!("releases.{}.json", channel(nightly));
                    let index = fetch(format!(
                        "https://github.com/mixxorz/Field/releases/download/{}/{}",
                        o.tag, feed
                    ))?
                    .with_config()
                    .limit(1_000_000)
                    .read_to_vec()?;
                    std::fs::write(dir.path().join(feed), index)?;
                }
                let mut f = File::create_new(dir.path().join(&o.asset))?;
                let mut body = fetch(url)?;
                let mut r = body.as_reader();
                let mut buf = vec![0; 524288];
                let mut n = 0;
                loop {
                    let len = r.read(&mut buf)?;
                    if len == 0 {
                        break;
                    }
                    n += len as u64;
                    ensure!(n <= o.size, "Package too large");
                    f.write_all(&buf[..len])?;
                    let _ = tx.send(Ok(Event::Progress(n * 100 / o.size)));
                }
                f.sync_all()?;
                drop(f);
                let s = Stage { dir, offer: o, sig };
                s.verify(key)?;
                Ok(Event::Ready(s))
            })());
        });
    }
    pub fn tick(&mut self, auto: bool) -> bool {
        if auto && self.stage.is_none() && Instant::now() >= self.next {
            self.start(false)
        }
        let Some(Ok(event)) = self.rx.as_ref().map(|r| r.try_recv()) else {
            return false;
        };
        match event {
            Ok(Event::Progress(n)) => {
                self.status = format!("Downloading   {n}%");
                return true;
            }
            Ok(Event::Checked(o)) => {
                self.status = if let Some(v) = &o {
                    format!(
                        "{}   {}",
                        v.tag,
                        if KEY.is_none() {
                            "Manual installation only"
                        } else {
                            "Available"
                        }
                    )
                } else {
                    "No newer builds on this channel".into()
                };
                self.offer = o
            }
            Ok(Event::Ready(stage)) => {
                self.status = "Ready to install".into();
                self.stage = Some(stage)
            }
            Err(e) => self.status = format!("Failed: {e:#}"),
        }
        self.rx = None;
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn stable_release() {
        assert!(!nightly_channel(&json!({}), Some("v1")));
        assert!(nightly_channel(&json!({}), Some("nightly-2026-12-26")));
        assert!(nightly_channel(
            &json!({"updateChannel":"nightly"}),
            Some("v1")
        ));
        assert!(!nightly_channel(
            &json!({"updateChannel":"stable"}),
            Some("nightly-2026-12-26")
        ));
        let release = json!({"tag_name":"v1","prerelease":false,"draft":false,"assets":[
            {"name":"Field-universal.zip","size":20},{"name":"Field-x64.msi","size":10},
            {"name":"Field-version-13.35.1930.txt"},{"name":"SHA256SUMS"}]});
        for asset in ["Field-universal.zip", "Field-x64.msi"] {
            let offer = select(
                std::slice::from_ref(&release),
                false,
                "nightly-2026-12-26",
                "13.35.1929",
                asset,
            )
            .unwrap()
            .unwrap();
            assert_eq!(offer.tag, "v1");
            assert!(
                select(
                    std::slice::from_ref(&release),
                    false,
                    "v1",
                    "13.35.1930",
                    asset
                )
                .unwrap()
                .is_none()
            );
        }
    }
    #[test]
    fn channels_and_versions() {
        let package = "Field-x64.msi";
        let releases=[("test-2026-12-30-abc",true,3),("nightly-2026-12-24",true,2),("v2",false,1)].map(|(tag,pre,v)|json!({"tag_name":tag,"prerelease":pre,"draft":false,"assets":[{"name":package,"size":10},{"name":format!("Field-version-13.28.{v}.txt")}]}));
        let pick = |n, tag, version| select(&releases, n, tag, version, package).unwrap();
        assert_eq!(
            pick(true, "test", "0.1.1").unwrap().tag,
            "nightly-2026-12-24"
        );
        assert_eq!(pick(false, "test", "0.1.1").unwrap().tag, "v2");
        assert!(pick(true, "nightly-2026-12-25", "0.1.1").is_none());
        assert!(pick(true, "v2", "13.28.2").is_none());
        assert!(pick(false, "v2", "13.27.9").is_none());
        assert!(version("13.28.65536").is_err());
        assert!(rank("nightly-2026-02-30", true).is_none());
    }
    #[test]
    fn windows_feed_and_payload_must_belong_to_the_same_release() {
        for (tag, nightly, suffix) in [
            ("v2", false, "win-x64"),
            ("nightly-2026-12-29", true, "win-x64-nightly"),
        ] {
            let package = format!("audio.field.analyzer-13.41.123-{suffix}-full.nupkg");
            let mut r = json!({"tag_name":tag,"draft":false,"prerelease":nightly,"assets":[
                {"name":"Field-version-13.41.123.txt"},
                {"name":format!("releases.{suffix}.json"),"size":512},
                {"name":package,"size":4096}
            ]});
            let pick = |r: &Value, current| {
                select_windows(std::slice::from_ref(r), nightly, "pr", current)
            };
            let o = pick(&r, "13.41.122").unwrap().unwrap();
            assert_eq!((o.asset, o.size), (package, 4096));
            assert!(pick(&r, "13.41.123").unwrap().is_none());
            r["assets"][2]["name"] = json!("unrelated.nupkg");
            assert!(pick(&r, "13.41.122").is_err());
            r["assets"][1]["name"] = json!("releases.win-x64-test.json");
            assert!(pick(&r, "13.41.122").unwrap().is_none());
        }
    }

    // Only the hosted packaging job runs this binary in a disposable install.
    // The production app never contains the fixture signer or accepts a local feed.
    #[cfg(windows)]
    #[test]
    #[ignore]
    fn installed_update() -> Result<()> {
        use ed25519_dalek::{Signer, SigningKey};
        ensure!(
            std::env::var("RUNNER_ENVIRONMENT")? == "github-hosted",
            "CI only"
        );
        let dir = tempfile::tempdir()?;
        let mut offer = Offer {
            tag: "nightly-2026-12-29".into(),
            nightly: true,
            asset: String::new(),
            version: std::env::var("VERSION")?,
            size: 0,
            notes: String::new(),
        };
        offer.asset = windows_asset(&offer);
        for name in [&offer.asset, "releases.win-x64-nightly.json"] {
            std::fs::copy(
                std::path::Path::new("out").join(name),
                dir.path().join(name),
            )?;
        }
        let bytes = std::fs::read(dir.path().join(&offer.asset))?;
        offer.size = bytes.len() as u64;
        let digest = format!("{:x}", Sha256::digest(&bytes));
        let key = SigningKey::from_bytes(&[17; 32]);
        let sig = key.sign(
            format!(
                "Field-v1\nnightly\n{}\n{}\n{}\n{}\n{digest}\n",
                offer.tag, offer.asset, offer.version, offer.size
            )
            .as_bytes(),
        );
        let stage = Stage { dir, offer, sig };
        let verified = stage.verify(key.verifying_key().to_bytes())?;
        stage.apply_windows(
            &verified,
            vec!["--smoke".into(), "--require-updater".into()],
        )
    }

    #[test]
    fn staged_bytes_and_metadata_authenticated() {
        use ed25519_dalek::{Signer, SigningKey};
        let key = SigningKey::from_bytes(&[17; 32]);
        let public = key.verifying_key().to_bytes();
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("Field-x64.msi");
        std::fs::write(&file, b"demo").unwrap();
        let digest = format!("{:x}", Sha256::digest(b"demo"));
        let sig = key
            .sign(format!("Field-v1\nstable\nv4\nField-x64.msi\n1.2.3\n4\n{digest}\n").as_bytes());
        let mut stage = Stage {
            dir,
            sig,
            offer: Offer {
                tag: "v4".into(),
                nightly: false,
                asset: "Field-x64.msi".into(),
                notes: String::new(),
                size: 4,
                version: "1.2.3".into(),
            },
        };
        assert_eq!(stage.verify(public).unwrap(), digest);
        assert_eq!(
            windows_asset(&stage.offer),
            "audio.field.analyzer-1.2.3-win-x64-full.nupkg"
        );
        stage.offer.nightly = true;
        assert_eq!(
            windows_asset(&stage.offer),
            "audio.field.analyzer-1.2.3-win-x64-nightly-full.nupkg"
        );
        assert!(stage.verify(public).is_err());
        stage.offer.nightly = false;
        std::fs::write(&file, b"edit").unwrap();
        assert!(stage.verify(public).is_err());
        assert!(KEY.is_none());

        let mut updates = Updates::new(&json!({}));
        assert!(!updates.available());
        updates.offer = Some(stage.offer.clone());
        assert!(updates.available());
        updates.offer = None;
        updates.stage = Some(stage);
        updates.next = Instant::now();
        updates.tick(true);
        assert!(updates.available() && !updates.busy());
    }
}
