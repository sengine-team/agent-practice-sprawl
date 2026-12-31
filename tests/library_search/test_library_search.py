"""``agent-practice-sprawl library-search`` (plan 5, Task 4), replayed from recorded responses.

No test here touches the network: ``fetch`` is injected everywhere, and the
HTTP layer is driven through a fake opener.
"""

from __future__ import annotations

import http.client
import io
import json
import urllib.error
import urllib.request
from dataclasses import replace
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest
from agent_practice_sprawl import hook
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.library_search import (
    fetching,
    library_search,
    search_command,
    search_terms,
)
from agent_practice_sprawl.library_search.depsdev import enrich
from agent_practice_sprawl.library_search.fetching import (
    USER_AGENT,
    FetchError,
    http_fetch,
    throttled,
)
from agent_practice_sprawl.library_search.library_search import (
    Candidate,
    query_sources,
    search,
)
from agent_practice_sprawl.library_search.search_report import Header, render_report
from agent_practice_sprawl.library_search.search_terms import (
    SearchInputError,
    TermsError,
    portfolio_roots,
    repo_names,
    validate_terms,
)
from agent_practice_sprawl.reuse.license_table import load_table

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Sequence
    from typing import NoReturn

    from agent_practice_sprawl.library_search.fetching import Fetch

FIXTURES = Path(__file__).parents[1] / "fixtures" / "search"
DEPS = "https://api.deps.dev/v3/"
NEED = "zebra-stripe-need-text for the secret billing parser"


def _read(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


_DEPS_FIXTURES = {
    f"{DEPS}systems/pypi/packages/backoff": "depsdev-package-pypi-backoff.json",
    f"{DEPS}systems/pypi/packages/backoff/versions/2.2.1": "depsdev-version-pypi-backoff.json",
    f"{DEPS}projects/github.com%2Ffixture-retry-org%2Fbackoff": "depsdev-project-fixture-retry-org-backoff.json",
    f"{DEPS}systems/cargo/packages/atomic-write-file": "depsdev-package-cargo-atomic-write-file.json",
    f"{DEPS}systems/cargo/packages/atomic-write-file/versions/0.3.1": "depsdev-version-cargo-atomic-write-file.json",
}


class Replay:
    """A ``fetch`` that answers from the fixtures and records every URL asked."""

    def __init__(self, *, down: tuple[str, ...] = ()) -> None:
        self.urls: list[str] = []
        self.down = down

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        if any(host in url for host in self.down):
            raise FetchError(f"{url}: offline")
        if url.startswith("https://crates.io/api/v1/crates?"):
            return _read("crates.json")
        if url.startswith("https://registry.npmjs.org/-/v1/search?"):
            return _read("npm.json")
        if url.startswith("https://search.ecosyste.ms/api/v1/search?"):
            return _read("ecosystems.json")
        if url.startswith("https://api.github.com/search/repositories?"):
            return _read("github.json")
        if url in _DEPS_FIXTURES:
            return _read(_DEPS_FIXTURES[url])
        raise FetchError(f"{url}: HTTP 404")


def _rows(report: str) -> list[str]:
    return [line for line in report.splitlines() if line.startswith("| ")][1:]


def _report(
    candidates: tuple[Candidate, ...],
    ship: Literal["private", "permissive"] = "private",
    failed: tuple[str, ...] = (),
    queried: tuple[str, ...] = ("pypi",),
) -> str:
    found = library_search.Found(candidates, failed)
    header = Header(NEED, "retry backoff", date(2026, 11, 24), queried, ship)
    return render_report(header, found, load_table())


def test_fixture_replay_produces_five_rows_plus_two() -> None:
    fetch = Replay()
    found = search("retry backoff", ["pypi", "npm", "crates"], fetch)
    assert len(found.candidates) == 5
    assert not found.failed
    report = _report(found.candidates, queried=("pypi", "npm", "crates"))
    rows = _rows(report)
    assert len(rows) == 7
    assert rows[-2].startswith("| standard library")
    assert rows[-1].startswith("| do nothing")
    # Scorecard 3.4 is the only one known, so it ranks first.
    assert rows[0].startswith("| [backoff]")
    assert "## Verdict and reason" in report
    assert "2026-11-24" in report
    assert "retry backoff" in report
    assert NEED in report


def test_enrich_reads_license_advisories_and_scorecard() -> None:
    base = Candidate(name="backoff", url="u", source="pypi")
    rich = enrich(base, Replay())
    assert rich.license == "MIT"
    assert rich.advisories == 0
    assert rich.scorecard == pytest.approx(3.4)
    assert rich.maintained == 0
    assert rich.last_release == "2022-10-05"


def test_enrich_keeps_what_it_has_when_deps_dev_is_down() -> None:
    base = Candidate(name="backoff", url="u", source="pypi", license="ISC")
    out = enrich(base, Replay(down=("deps.dev",)))
    assert out.license == "ISC"
    assert out.scorecard is None
    assert out.notes


def test_license_verdict_column_uses_ship() -> None:
    mit = Candidate(name="lib", url="u", source="pypi", license="MIT")
    assert "| MIT: allow |" in _report((mit,), "private")
    assert "| MIT: vendor-with-notice |" in _report((mit,), "permissive")
    none = replace(mit, license="")
    assert "none listed: avoid" in _report((none,))
    down = replace(none, notes=("deps.dev version: timed out",))
    assert "| unknown: deps.dev failed |" in _report((down,))
    assert "none listed" not in _report((down,))


def test_a_candidate_deps_dev_failed_for_reports_an_unknown_license() -> None:
    base = Candidate(name="backoff", url="https://x", source="pypi")
    out = enrich(base, Replay(down=("deps.dev",)))
    assert "| unknown: deps.dev failed |" in _report((out,))


def test_offline_report_states_sources_unavailable() -> None:
    fetch = Replay(down=("crates.io", "npmjs.org", "ecosyste.ms"))
    found = search("retry backoff", ["pypi", "npm", "crates"], fetch)
    assert not found.candidates
    assert len(found.failed) == 3
    report = _report(
        found.candidates, failed=found.failed, queried=("pypi", "npm", "crates")
    )
    assert "No verdict possible: sources unavailable." in report
    for source in ("pypi", "npm", "crates"):
        assert f"{source}:" in report


def test_one_failed_source_is_listed_and_the_rest_still_report() -> None:
    found = search("atomic write", ["crates", "npm"], Replay(down=("npmjs.org",)))
    assert found.candidates
    assert [f.split(":")[0] for f in found.failed] == ["npm"]
    report = _report(found.candidates, failed=found.failed, queried=("crates", "npm"))
    assert "No verdict possible" not in report
    assert "npm: " in report


def test_user_agent_is_generic() -> None:
    seen: list[urllib.request.Request] = []

    class Body:
        def __enter__(self) -> Body:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return b"{}"

    def opener(request: urllib.request.Request, timeout: float) -> Body:
        assert timeout > 0
        seen.append(request)
        return Body()

    assert http_fetch("https://crates.io/api/v1/crates?q=x", opener=opener) == b"{}"
    (request,) = seen
    assert USER_AGENT == "agent-practice-sprawl-library-search"
    headers = {k.lower(): v for k, v in request.header_items()}
    assert headers["user-agent"] == "agent-practice-sprawl-library-search"
    assert set(headers) <= {"user-agent", "accept"}


def test_http_errors_become_fetch_errors() -> None:
    def opener(request: urllib.request.Request, timeout: float) -> object:
        raise OSError("connection refused")

    with pytest.raises(FetchError):
        http_fetch("https://crates.io/x", opener=opener)


@pytest.mark.parametrize(
    "terms",
    [
        "",
        "   ",
        "one two three four five six",
        "a/b",
        "me@example",
        "file.py",
        "café au lait",
        "retry-backoff",
        "retry\nbackoff",
        "a  b",
    ],
)
def test_terms_rejected_if_malformed(terms: str) -> None:
    with pytest.raises(TermsError):
        validate_terms(terms, frozenset())


def test_terms_accept_one_to_five_plain_words() -> None:
    assert validate_terms("retry", frozenset()) == "retry"
    assert (
        validate_terms("Atomic file write 2 x", frozenset()) == "Atomic file write 2 x"
    )


def _repo(path: Path) -> None:
    (path / ".git").mkdir(parents=True)


def test_terms_rejected_if_private(tmp_path: Path) -> None:
    root = tmp_path / "projects"
    for name in ("widget-engine", "Pantry"):
        _repo(root / name)
    (root / "kitchen").mkdir()
    (root / "file.txt").write_text("x", encoding="utf-8")
    config = tmp_path / "portfolio.toml"
    config.write_text(f"roots = [{json.dumps(str(root))}]\n", encoding="utf-8")
    names = repo_names(portfolio_roots(config))
    assert names == frozenset({"widget-engine", "pantry"})
    for term in (
        "pantry",
        "PANTRY",
        "retry pantry",
        "widget engine",
        "widget engine catalog",
        "the widgetengine",
    ):
        with pytest.raises(TermsError) as raised:
            validate_terms(term, names)
        assert "choose another generic word" in str(raised.value)
    assert validate_terms("retry backoff", names) == "retry backoff"
    assert validate_terms("widget catalog", names) == "widget catalog"
    # A plain folder that is not a git repo does not count.
    assert validate_terms("kitchen timer", names) == "kitchen timer"


def test_roots_option_wins_and_no_roots_is_an_error(tmp_path: Path) -> None:
    _repo(tmp_path / "given" / "alpha")
    missing = tmp_path / "missing.toml"
    roots = portfolio_roots(missing, [tmp_path / "given"])
    assert repo_names(roots) == frozenset({"alpha"})
    with pytest.raises(SearchInputError, match="--roots"):
        portfolio_roots(missing)


def test_command_without_roots_exits_2_and_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "nowhere"))
    fetch = Replay()
    monkeypatch.setattr(search_command, "make_fetch", lambda: fetch)
    out = tmp_path / "r.md"
    code = main(
        [
            "library-search",
            "--root",
            str(tmp_path),
            "--terms",
            "retry",
            "--out",
            str(out),
        ]
    )
    assert code == 2
    assert not fetch.urls
    assert not out.exists()
    _repo(tmp_path / "projects" / "secretproj")
    code = main(
        ["library-search", "--root", str(tmp_path), "--terms", "secretproj catalog",
         "--roots", str(tmp_path / "projects"), "--out", str(out)]
    )  # fmt: skip
    assert code == 2
    assert not fetch.urls


def test_need_text_never_leaves_the_machine() -> None:
    fetch = Replay()
    search("retry backoff", ["pypi", "npm", "crates", "github"], fetch)
    assert fetch.urls
    for url in fetch.urls:
        assert "zebra" not in url
        assert "billing" not in url


def test_github_is_opt_in_and_the_report_says_it_is_rate_limited() -> None:
    quiet = Replay()
    search("atomic write", ["pypi", "npm", "crates"], quiet)
    assert not any("api.github.com" in url for url in quiet.urls)
    loud = Replay()
    found = search("atomic write", ["github"], loud)
    assert any(
        url.startswith("https://api.github.com/search/repositories?q=atomic+write")
        for url in loud.urls
    )
    assert len(found.candidates) == 5
    assert "rate-limited" in _report(found.candidates, queried=("github",))
    assert "rate-limited" not in _report(found.candidates, queried=("npm",))


def test_query_urls_carry_only_the_terms() -> None:
    fetch = Replay()
    query_sources("retry backoff", ["pypi", "npm", "crates", "github"], fetch)
    assert fetch.urls == [
        "https://search.ecosyste.ms/api/v1/search?q=retry+backoff&ecosystem=pypi&limit=10&suggestions=false",
        "https://registry.npmjs.org/-/v1/search?text=retry+backoff&size=10",
        "https://crates.io/api/v1/crates?q=retry+backoff&per_page=10",
        "https://api.github.com/search/repositories?q=retry+backoff&per_page=10",
    ]


def test_crates_rate_limited() -> None:
    now = [100.0]
    slept: list[float] = []

    def clock() -> float:
        return now[0]

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    calls: list[float] = []

    def inner(url: str) -> bytes:
        calls.append(clock())
        return b"{}"

    fetch: Callable[[str], bytes] = throttled(inner, clock=clock, sleep=sleep)
    fetch("https://crates.io/api/v1/crates?q=a")
    now[0] += 0.25
    fetch("https://crates.io/api/v1/crates?q=b")
    fetch("https://registry.npmjs.org/-/v1/search?text=a")
    fetch("https://crates.io/api/v1/crates?q=c")
    assert slept == [pytest.approx(0.75), pytest.approx(1.0)]
    crates_calls = [calls[0], calls[1], calls[3]]
    assert all(b - a >= 1.0 for a, b in pairwise(crates_calls))


def test_bad_json_marks_the_source_failed() -> None:
    def fetch(url: str) -> bytes:
        return b"<html>not json</html>"

    found = query_sources("retry", ["npm"], fetch)
    assert not found.candidates
    assert found.failed
    assert found.failed[0].startswith("npm:")


def test_command_writes_the_report_with_ship_from_sprawl_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "agent-practice-sprawl.toml").write_text(
        '[growth]\nsource = ["**"]\n[licenses]\nship = "permissive"\n',
        encoding="utf-8",
    )
    config_home = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    (config_home / "agent-practice-sprawl").mkdir(parents=True)
    (config_home / "agent-practice-sprawl" / "portfolio.toml").write_text(
        f"roots = [{json.dumps(str(tmp_path / 'projects'))}]\n", encoding="utf-8"
    )
    _repo(tmp_path / "projects" / "secretproj")
    fetch = Replay()
    monkeypatch.setattr(search_command, "make_fetch", lambda: fetch)
    out = tmp_path / "out" / "report.md"
    code = main(
        [
            "library-search",
            "--root", str(repo),
            "--terms", "retry backoff",
            "--ecosystems", "pypi",
            "--need", NEED,
            "--out", str(out),
        ]
    )  # fmt: skip
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert "MIT: vendor-with-notice" in text
    assert NEED in text
    assert not any("zebra" in url for url in fetch.urls)
    refused = main(
        [
            "library-search",
            "--root",
            str(repo),
            "--terms",
            "secretproj",
            "--out",
            str(out),
        ]
    )
    assert refused == 2
    assert not any("secretproj" in url for url in fetch.urls)


def test_command_rejects_an_unknown_ecosystem(tmp_path: Path) -> None:
    code = main(
        ["library-search", "--root", str(tmp_path), "--terms", "retry", "--ecosystems", "gem", "--out", str(tmp_path / "r.md")]
    )  # fmt: skip
    assert code == 2


def test_the_stop_hook_and_check_never_search(
    git_repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scripts = Path(__file__).parents[2] / "scripts" / "lib" / "agent_practice_sprawl"
    check = [scripts / "commands/judge.py", scripts / "commands" / "check.py"]
    for path in (Path(hook.__file__), *check, *(scripts / "checks").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "library_search" not in text
        assert "search_command" not in text
    asked: list[str] = []

    def refuse(_opener: object, request: urllib.request.Request, **_: object) -> None:
        asked.append(request.full_url)
        raise urllib.error.URLError("no network in tests")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)
    searched: list[str] = []
    real_search = search_command.search

    def record(
        terms: str, ecosystems: Sequence[str], fetch: Fetch
    ) -> library_search.Found:
        searched.append(terms)
        return real_search(terms, ecosystems, fetch)

    # The one function every library search goes through, local ones included.
    monkeypatch.setattr(search_command, "search", record)
    entered: list[argparse.Namespace] = []
    real_cli_main = search_command.cli_main
    # A call of the subcommand itself, which may fail before it searches.
    monkeypatch.setattr(search_command, "cli_main", entered.append)
    for name in ("LIZARD", "JSCPD", "GRIMP", "DEPCRUISE"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    root = git_repo({"src/a.py": "x = 1\n", "AGENTS.md": "# a\n"})
    for command in ("init", "check", "update"):
        assert main([command, "--root", str(root)]) == 0
    assert asked == []
    assert searched == []
    assert entered == []
    # The same guard does see a real search.
    monkeypatch.setattr(search_command, "cli_main", real_cli_main)
    options = ["--roots", str(tmp_path), "--ecosystems", "npm", "--out", str(tmp_path / "r")]  # fmt: skip
    main(["library-search", "--root", str(root), "--terms", "retry", *options])
    assert asked
    assert searched == ["retry"]


def test_default_cli_ecosystems_leave_github_out() -> None:
    assert search_command.DEFAULT_ECOSYSTEMS == "pypi,npm,crates"
    assert search_terms.SOURCES == ("pypi", "npm", "crates", "github")


def test_truncated_response_lists_the_source_and_the_report_is_still_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Truncated:
        def __enter__(self) -> Truncated:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            raise http.client.IncompleteRead(b"{")

    def opener(request: urllib.request.Request, /, *, timeout: float) -> Truncated:
        return Truncated()

    with pytest.raises(FetchError, match="IncompleteRead"):
        http_fetch("https://registry.npmjs.org/x", opener=opener)
    found = query_sources("retry", ["npm"], lambda url: http_fetch(url, opener=opener))
    assert found.failed
    assert found.failed[0].startswith("npm:")
    _repo(tmp_path / "projects" / "other")
    monkeypatch.setattr(
        search_command, "make_fetch", lambda: lambda url: http_fetch(url, opener=opener)
    )
    out = tmp_path / "r.md"
    code = main(
        ["library-search", "--root", str(tmp_path), "--terms", "retry", "--ecosystems", "npm",
         "--roots", str(tmp_path / "projects"), "--out", str(out)]
    )  # fmt: skip
    assert code == 0
    assert "No verdict possible: sources unavailable." in out.read_text(
        encoding="utf-8"
    )


def test_redirects_are_followed_only_to_https() -> None:
    handler = fetching.HttpsOnlyRedirect()
    request = urllib.request.Request("https://crates.io/api/v1/crates?q=a")
    message = http.client.HTTPMessage()
    with pytest.raises(urllib.error.URLError, match="non-https"):
        handler.redirect_request(
            request, io.BytesIO(), 302, "Found", message, "http://evil.example/x"
        )
    followed = handler.redirect_request(
        request, io.BytesIO(), 302, "Found", message, "https://static.crates.io/x"
    )
    assert followed is not None
    assert followed.full_url == "https://static.crates.io/x"
    opener = urllib.request.build_opener(fetching.HttpsOnlyRedirect)
    assert any(isinstance(h, fetching.HttpsOnlyRedirect) for h in opener.handlers)


def test_a_redirect_to_http_makes_the_source_fail() -> None:
    def refuse(request: urllib.request.Request, /, *, timeout: float) -> NoReturn:
        raise urllib.error.URLError("refused a redirect to a non-https URL (http)")

    found = query_sources("retry", ["npm"], lambda url: http_fetch(url, opener=refuse))
    assert found.failed
    assert "non-https" in found.failed[0]


def test_report_shows_only_https_links_and_explains_usage() -> None:
    odd = Candidate(
        name="a|b", url="javascript:alert(1)", source="npm", last_release="2026|01\n02"
    )
    ok = Candidate(name="fine", url="https://example.org/x", source="npm")
    report = _report((odd, ok))
    assert "javascript:" not in report
    assert "[fine](https://example.org/x)" in report
    assert "| a/b |" in report
    assert "2026/01 02" in report
    assert "only breaks ties" in report


def test_missing_default_version_is_noted() -> None:
    def fetch(url: str) -> bytes:
        return b'{"versions": [{"versionKey": {"version": "1"}}]}'

    out = enrich(Candidate(name="x", url="u", source="pypi"), fetch)
    assert any("no default version" in n for n in out.notes)


def test_a_missing_or_empty_root_is_refused(tmp_path: Path) -> None:
    missing = tmp_path / "gone"
    with pytest.raises(SearchInputError, match="gone"):
        portfolio_roots(tmp_path / "none.toml", [missing])
    config = tmp_path / "portfolio.toml"
    config.write_text(f"roots = [{json.dumps(str(missing))}]\n", encoding="utf-8")
    with pytest.raises(SearchInputError, match="gone"):
        portfolio_roots(config)
    plain = tmp_path / "plain"
    (plain / "folder").mkdir(parents=True)
    with pytest.raises(SearchInputError, match="plain"):
        repo_names(portfolio_roots(tmp_path / "none.toml", [plain]))


def test_command_refuses_an_empty_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "empty").mkdir()
    fetch = Replay()
    monkeypatch.setattr(search_command, "make_fetch", lambda: fetch)
    code = main(
        ["library-search", "--root", str(tmp_path), "--terms", "retry",
         "--roots", str(tmp_path / "empty"), "--out", str(tmp_path / "r.md")]
    )  # fmt: skip
    assert code == 2
    assert not fetch.urls


def test_urls_with_parentheses_or_spaces_are_not_linked() -> None:
    bad = [
        Candidate(name="p", url="https://x.org/a)b", source="npm"),
        Candidate(name="q", url="https://x.org/a b", source="npm"),
        Candidate(name="r", url="https://x.org/(a", source="npm"),
    ]
    report = _report(tuple(bad))
    assert "](" not in report.split("| Candidate")[1].split("standard library")[0]


def test_notes_and_errors_are_plain_text() -> None:
    odd = Candidate(name="a|b\nc", url="u", source="npm", notes=("x",))
    assert "- a/b c: x" in _report((odd,))

    def opener(request: urllib.request.Request, /, *, timeout: float) -> NoReturn:
        raise TimeoutError

    with pytest.raises(FetchError) as raised:
        http_fetch("https://crates.io/x", opener=opener)
    assert str(raised.value) == "crates.io: TimeoutError"
