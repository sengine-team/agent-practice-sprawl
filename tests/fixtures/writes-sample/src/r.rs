fn regressions() {
    unsafe {
        crate::config::level = 2;
        self::LOCAL = 3;
    }
}

unsafe fn missing() {
    dependency::LEVEL = 7;
}
