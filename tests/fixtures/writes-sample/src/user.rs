use crate::state::LEVEL;
use crate::state as st;
use crate::{state::LEVEL as L2, COUNTER};
use super::state::*;

unsafe fn bump() {
    LEVEL = 1;
    st::LEVEL = 2;
    L2 += 3;
    COUNTER = 4;
    super::state::LEVEL = 5;
    let mut x = 0;
    x = 6;
}
