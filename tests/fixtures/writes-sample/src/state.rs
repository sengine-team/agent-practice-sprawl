pub static mut LEVEL: i32 = 0;

unsafe fn reset() {
    LEVEL = 0;
    crate::state::LEVEL = 1;
}
pub static mut COUNTER: i32 = 0;
