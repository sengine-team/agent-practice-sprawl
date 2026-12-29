"""Weakenings of hygiene, licence, exception, contract and generated-file rules."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.guardrails.charter_diff import Weakening
from agent_practice_sprawl.guardrails.limit_diff import opt_int_raised
from agent_practice_sprawl.guardrails.permission_diff import uncovered

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config


def compare_hygiene_and_licenses(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    if head.hygiene.pytest_timeout and not cur.hygiene.pytest_timeout:
        out.append(Weakening("hygiene.pytest_timeout", "true", "false"))
    h_max, c_max = head.hygiene.max_files_per_dir, cur.hygiene.max_files_per_dir
    if h_max > 0 and (c_max == 0 or c_max > h_max):
        out.append(Weakening("hygiene.max_files_per_dir", str(h_max), str(c_max)))
    for key, before, after in (
        (
            "hygiene.max_unpushed_commits",
            head.hygiene.max_unpushed_commits,
            cur.hygiene.max_unpushed_commits,
        ),
        (
            "hygiene.max_root_source_files",
            head.hygiene.max_root_source_files,
            cur.hygiene.max_root_source_files,
        ),
    ):
        if opt_int_raised(before, after):
            out.append(
                Weakening(key, str(before), "unset" if after is None else str(after))
            )
    if head.reuse.licenses is None:
        return
    if cur.reuse.licenses is None:
        out.append(Weakening("licenses", "enabled", "removed"))
        return
    if head.reuse.licenses.bundles and not cur.reuse.licenses.bundles:
        out.append(Weakening("licenses.bundles", "true", "false"))
    out.extend(
        Weakening(f"licenses.overrides.{ident}", "none", "added")
        for ident in sorted(
            cur.reuse.licenses.overrides.keys() - head.reuse.licenses.overrides.keys()
        )
    )


def compare_exceptions_and_rules(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    head_ex = {e.edge: e for e in head.exceptions}
    for exc in cur.exceptions:
        old = head_ex.get(exc.edge)
        if old is None:
            out.append(Weakening(f"exception.{exc.edge}", "none", "added"))
        elif old.expires is not None and (
            exc.expires is None or exc.expires > old.expires
        ):
            out.append(
                Weakening(
                    f"exception.{exc.edge}.expires",
                    old.expires.isoformat(),
                    "none" if exc.expires is None else exc.expires.isoformat(),
                )
            )
    cur_rej = {r.name: r for r in cur.rejected}
    for rej in head.rejected:
        after_rej = cur_rej.get(rej.name)
        if after_rej is None:
            out.append(Weakening(f"rejected.{rej.name}", "present", "removed"))
        elif removed := sorted(set(rej.paths) - set(after_rej.paths)):
            out.append(
                Weakening(f"rejected.{rej.name}.paths", ", ".join(removed), "removed")
            )
    cur_bounds = {b.name for b in cur.boundaries}
    out.extend(
        Weakening(f"boundary.{bound.name}", "present", "removed")
        for bound in head.boundaries
        if bound.name not in cur_bounds
    )


def compare_contracts_and_adr_trace(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    """Removing a contracts entry or moving ``since`` later hides drift a check saw."""
    h_con, c_con = head.contracts, cur.contracts
    for key, before, after in (
        ("contracts.ts_packages", h_con.ts_packages, c_con.ts_packages),
        (
            "contracts.cpp_libraries",
            [lib.name for lib in h_con.cpp_libraries],
            [lib.name for lib in c_con.cpp_libraries],
        ),
        ("contracts.rust_required", h_con.rust_required, c_con.rust_required),
    ):
        if removed := sorted(set(before) - set(after)):
            out.append(Weakening(key, ", ".join(removed), "removed"))
    h_since, c_since = head.adr_trace.since, cur.adr_trace.since
    if h_since is not None and c_since is not None and c_since > h_since:
        out.append(
            Weakening("adr_trace.since", h_since.isoformat(), c_since.isoformat())
        )


def compare_generators_and_schemas(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    """Dropped or narrowed generators, a doubled timeout, or new schema sources hide drift."""
    h_con, c_con = head.contracts, cur.contracts
    current = {gen.name: gen for gen in c_con.generated}
    for gen in h_con.generated:
        if (now := current.get(gen.name)) is None:
            out.append(Weakening("contracts.generated", gen.name, "removed"))
        elif narrowed := uncovered(gen.outputs, now.outputs):
            key = f"contracts.generated.{gen.name}.outputs"
            out.append(Weakening(key, ", ".join(narrowed), "narrowed"))
    if c_con.generated_timeout > 2 * h_con.generated_timeout:
        out.append(
            Weakening(
                "contracts.generated_timeout",
                str(h_con.generated_timeout),
                str(c_con.generated_timeout),
            )
        )
    previous = {src.shape: src for src in h_con.schema_sources}
    for src in c_con.schema_sources:
        old = previous.get(src.shape)
        if old != src:
            before = "none" if old is None else old.source
            out.append(
                Weakening(f"contracts.schema_sources.{src.shape}", before, src.source)
            )
