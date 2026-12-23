use std::fs::File;
use cellar_freearc_native::writer::{write_archive, InputFile};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let out = &args[1];
    let files = vec![
        InputFile { name: "hello.txt".into(), bytes: b"hello shard\n".to_vec() },
        InputFile { name: "work/work/build01.bat".into(), bytes: b"@echo off\r\nmd \"built\"\r\necho ok > \"built\\\\proof.txt\"\r\nexit /b 0\r\n".to_vec() },
        InputFile { name: "work/work/marker.txt".into(), bytes: b"staging\n".to_vec() },
    ];
    let mut f = File::create(out).unwrap();
    write_archive(&mut f, &files).unwrap();
}
