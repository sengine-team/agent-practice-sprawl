"""Functions that look a little like helpers and are not."""


def swap(text):
    out = open("log.txt", "w")
    out.write(text.replace("a", "b"))
    return text.replace("c", "d")


def replace_in_file(path, old, new):
    with open(path, "w") as handle:
        handle.write(old.replace(old, new))


def plain(text):
    return text.strip()


def run_cli(argv=None):
    import argparse
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(sys.argv[1:] if argv is None else argv)


def colour(r, g, b):
    return "#%02x%02x%02x" % (r, g, b)


def load_json_logged(obj, path):
    logging.info(json.dumps(obj))
    return Image.open(path)


def short_hash(text):
    with open("note.txt") as handle:
        handle.read()
    return hashlib.sha256(text.encode()).hexdigest()


def poll(check):
    for n in range(5):
        size = 2 ** n
        if check(size):
            return size
        time.sleep(1)
    return None


def is_flag(arg):
    return arg.startswith("-")


def split_pair(text):
    return text.partition("=")


def parts(text):
    return [int(piece) for piece in text.split("-")]


def new_year():
    return date(2020, 1, 1)


# The replacements each purpose rule recommends match no rule.


def digest_modern(handle):
    return hashlib.file_digest(handle, "sha256")


def inside_relative(base: Path, target: str) -> bool:
    return (base / target).resolve().is_relative_to(base.resolve())


def no_parent_parts(relative: str) -> bool:
    path = Path(relative)
    return path.is_absolute() or ".." in path.parts


def prefix_after_resolve(root: Path, name: str) -> bool:
    root.resolve()
    return name.startswith("tmp")


@retry(wait=wait_exponential(multiplier=1))
def fetch_with_tenacity(call):
    return call()


def hex_and_base64(data: bytes) -> tuple[str, bytes, bytes]:
    return data.hex(), bytes.fromhex("00ff"), base64.b64encode(data)


def read_toml(text: str):
    return tomllib.loads(text)


def parse_iso_day(text: str):
    return date.fromisoformat(text)
