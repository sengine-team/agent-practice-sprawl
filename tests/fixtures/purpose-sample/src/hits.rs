use std::fs;
use std::io;

pub fn write_atomic(path: &str, text: &str) -> io::Result<()> {
    let tmp = format!("{path}.tmp");
    fs::write(&tmp, text)?;
    fs::rename(&tmp, path)
}

pub fn swap(text: &str) -> String {
    text.replace("a", "b")
}
