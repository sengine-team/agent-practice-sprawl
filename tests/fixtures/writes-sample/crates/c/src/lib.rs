mod state {
    pub static mut LEVEL: i32 = 0;
}

unsafe fn lib_write() {
    crate::state::LEVEL = 1;
}
