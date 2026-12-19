use std::fs;
use std::path::Path;

pub fn create(p: &str) {
    if !Path::new(p).exists() {
        fs::write(p, "x").unwrap();
    }
}

pub fn create_fixed(p: &str) {
    fs::OpenOptions::new().write(true).create_new(true).open(p).unwrap();
}

pub fn make_dir(out: &Path) {
    if !out.is_dir() {
        fs::create_dir(out).unwrap();
    }
}

pub fn make_dir_fixed(out: &Path) {
    fs::create_dir_all(out).unwrap();
}

pub fn delete(p: &Path) {
    if p.exists() {
        fs::remove_file(p).unwrap();
    }
}

pub fn replace(p: &Path) {
    if p.is_file() {
        fs::write(p, "new").unwrap();
    }
}

pub fn create_after_return(p: &Path) {
    if p.exists() {
        return;
    }
    fs::write(p, "x").unwrap();
}

pub fn message_only(p: &Path) {
    if !p.exists() {
        println!("missing");
    }
}

pub fn fresh_temp() {
    let work = tempfile::tempdir().unwrap();
    if !work.path().exists() {
        fs::create_dir(work.path()).unwrap();
    }
}
