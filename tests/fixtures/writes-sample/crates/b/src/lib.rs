mod state;

unsafe fn same_crate() {
    crate::state::LEVEL = 1;
}
