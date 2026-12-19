#include <cstdio>
#include <filesystem>
#include <fstream>
#include <unistd.h>

namespace fs = std::filesystem;

void create(const char *p) {
    if (!fs::exists(p)) {
        std::fclose(std::fopen(p, "w"));
    }
}

void make_dir(const fs::path &out) {
    if (!std::filesystem::exists(out)) {
        fs::create_directory(out);
    }
}

void make_dir_fixed(const fs::path &out) {
    fs::create_directories(out);
}

void remove_it(const fs::path &p) {
    if (fs::exists(p)) {
        fs::remove(p);
    }
}

void access_it(const char *p) {
    if (access(p, W_OK) == 0) {
        FILE *f = fopen(p, "w");
        fclose(f);
    }
}

void create_after_return(const char *p) {
    if (fs::exists(p)) {
        return;
    }
    std::fclose(std::fopen(p, "w"));
}

void message_only(const char *p) {
    if (!fs::exists(p)) {
        std::puts("missing");
    }
}

void fresh_temp() {
    fs::path work = fs::temp_directory_path() / "x";
    if (!fs::exists(work)) {
        fs::create_directory(work);
    }
}

void replace_it(const char *p) {
    if (fs::exists(p)) {
        std::fclose(std::fopen(p, "w"));
    }
}
