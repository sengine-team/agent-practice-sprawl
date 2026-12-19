namespace local {
int counter = 0;
extern int shared;
}

void regressions() {
    local::counter = 1;
    local::shared = 2;
    other::value = 3;
}
