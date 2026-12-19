mod frozen;

unsafe fn other_crate() {
    crate::state::LEVEL = 1;
    crate::frozen::FROZEN = 2;
}
