#include <cstdio>
#include <fstream>
#include <filesystem>

void writes(Db& db, const char* name) {
    std::ofstream out("log.txt");
    std::ifstream in("read.txt");
    FILE* f = fopen("app.log", "a");
    FILE* g = fopen("read.log", "r");
    std::filesystem::create_directories(name);
    fs::remove("old.txt");
    setenv("SPRAWL_HOME", "/x", 1);
    unsetenv("SPRAWL_X");
    db.exec("DELETE FROM runs");
    db.exec("SELECT 1");
    state::counter = 2;
}
