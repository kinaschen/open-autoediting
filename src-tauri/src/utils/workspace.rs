//! Only reclaim a task folder we recorded locally, never arbitrary output folders.
use std::{
    fs,
    io::{self, Write},
    path::Path,
    time::Duration,
};
use tempfile::NamedTempFile;

const PREFIX: &str = ".editing-";

pub fn track(records: &Path, work: &Path) -> io::Result<NamedTempFile> {
    fs::create_dir_all(records)?;
    let root = work.parent().unwrap().canonicalize()?;
    reclaim(records, &root, Duration::from_secs(24 * 3600));
    let mut record = tempfile::Builder::new()
        .prefix(PREFIX)
        .tempfile_in(records)?;
    record.as_file().try_lock().map_err(io::Error::other)?;
    let marker = record.path().file_name().unwrap();
    fs::File::create_new(work.join(marker))?;
    record.write_all(serde_json::to_string(&work.canonicalize()?)?.as_bytes())?;
    Ok(record)
}

fn reclaim(records: &Path, root: &Path, age: Duration) {
    let Ok(entries) = fs::read_dir(records) else {
        return;
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        if !name.to_string_lossy().starts_with(PREFIX)
            || !entry.file_type().is_ok_and(|t| t.is_file())
        {
            continue;
        }
        let Ok(file) = fs::File::open(entry.path()) else {
            continue;
        };
        if !file
            .metadata()
            .and_then(|m| m.modified())
            .is_ok_and(|t| t.elapsed().is_ok_and(|d| d >= age))
            || file.try_lock().is_err()
        {
            continue;
        }
        let Ok(path) = serde_json::from_reader::<_, std::path::PathBuf>(&file) else {
            continue;
        };
        if path.parent() != Some(root)
            || !path
                .file_name()
                .is_some_and(|n| n.to_string_lossy().starts_with(PREFIX))
        {
            continue;
        }
        if matches!(path.try_exists(), Ok(true)) {
            if path.canonicalize().ok().as_ref() != Some(&path) || !path.join(&name).is_file() {
                continue;
            }
            let Ok(mut items) = fs::read_dir(&path) else {
                continue;
            };
            if !items.all(|item| {
                item.is_ok_and(|e| {
                    e.file_name() == name
                        || (e
                            .file_name()
                            .to_string_lossy()
                            .starts_with("open-autoediting-")
                            && e.file_type().is_ok_and(|t| t.is_dir()))
                })
            }) {
                continue;
            }
            if fs::remove_dir_all(&path).is_err() {
                continue;
            }
        }
        if matches!(path.try_exists(), Ok(false)) {
            drop(file);
            let _ = fs::remove_file(entry.path());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reclaim_only_abandoned_recorded_work() {
        let root = tempfile::tempdir().unwrap();
        let records = root.path().join("records");
        let work = root.path().join(".editing-one");
        let unrelated = root.path().join(".editing-two");
        fs::create_dir(&work).unwrap();
        fs::create_dir(&unrelated).unwrap();
        let record = track(&records, &work).unwrap();
        let sweep = || {
            reclaim(
                &records,
                &root.path().canonicalize().unwrap(),
                Duration::ZERO,
            )
        };
        sweep();
        assert!(work.exists());
        drop(record.keep().unwrap());
        fs::write(work.join("personal.mp4"), b"keep").unwrap();
        sweep();
        assert!(work.exists());
        fs::remove_file(work.join("personal.mp4")).unwrap();
        sweep();
        assert!(!work.exists());
        assert!(unrelated.exists());
    }
}
