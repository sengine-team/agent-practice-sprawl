static mut COUNTER: i32 = 0;

pub mod inline {
    pub static mut DEPTH: i32 = 0;
}

fn same_file() {
    unsafe {
        crate::COUNTER = 1;
        COUNTER += 1;
        crate::inline::DEPTH = 2;
        self::COUNTER = 3;
    }
}

static mut LEVEL: i32 = 0;

unsafe fn same_name() {
    crate::state::LEVEL = 4;
}
