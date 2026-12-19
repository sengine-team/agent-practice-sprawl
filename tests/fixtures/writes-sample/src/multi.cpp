namespace n {
static int a = 0, b = 0;
}

void multi() {
    n::a = 1;
    n::b = 2;
    m::c = 3;
}
