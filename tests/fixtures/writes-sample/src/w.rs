use std::fs::{self, File, OpenOptions};

const OUT: &str = "out/report.txt";

fn writes(conn: &Connection, name: &str) {
    fs::write("log.txt", b"x").unwrap();
    std::fs::create_dir_all(name).unwrap();
    File::create(OUT).unwrap();
    fs::read("read.txt").unwrap();
    fs::rename("a", "b").unwrap();
    OpenOptions::new().append(true).open("app.log").unwrap();
    OpenOptions::new().read(true).open("read.log").unwrap();
    std::env::set_var("SPRAWL_HOME", "/x");
    env::remove_var(name);
    conn.execute("UPDATE runs SET x = 1", []).unwrap();
    conn.execute("SELECT 1", []).unwrap();
    unsafe { crate::state::COUNTER = 1; }
}

fn more_writes(name: &str) {
    fs::File::create("made.txt").unwrap();
    fs::DirBuilder::new().mode(0o700).create("made-dir").unwrap();
    std::os::unix::fs::symlink(name, "link").unwrap();
    fs::File::open("read.txt").unwrap();
    unix::fs::symlink(name, "short-link").unwrap();
}
