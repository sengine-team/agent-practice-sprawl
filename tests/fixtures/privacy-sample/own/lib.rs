#[doc(hidden)]
pub fn secret() -> u8 {
    1
}

pub fn open() -> u8 {
    secret()
}
