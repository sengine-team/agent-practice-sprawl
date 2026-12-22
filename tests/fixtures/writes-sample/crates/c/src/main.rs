mod state {
    pub static mut LEVEL: i32 = 0;
}

fn main() {
    unsafe {
        crate::state::LEVEL = 2;
    }
}
