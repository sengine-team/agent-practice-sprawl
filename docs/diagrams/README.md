---
kind: reference
status: active
created: 2026-12-01
last_verified: 2026-12-11
---

# Agent Practice Sprawl diagrams

Each picture is a PlantUML source with its rendered SVG beside it. [Architecture](../architecture.md) explains them in order.

| Picture | What it shows | Follows the code in |
| --- | --- | --- |
| [context.svg](context.svg) | System context: the developer, the coding agents, the measured repository, the measuring tools and the registries. Links to the container view. | `install.sh`, `hooks/`, `scripts/lib/agent_practice_sprawl/cli.py` |
| [container.svg](container.svg) | Containers: the installer, the CLI, the agent plugin, and the files they read and write. Links back to context and on to the CLI components. | `install.sh`, `scripts/build-plugin`, `hooks/hooks.json` |
| [component-cli.svg](component-cli.svg) | Components inside the CLI, grouped by responsibility. Links back to the container view. | `[[module]]` groups in `agent-practice-sprawl.toml`, `scripts/lib/agent_practice_sprawl/` |
| [check-flow.svg](check-flow.svg) | Activity diagram of `check`, from loading the config to the exit code. | `commands/check.py`, `checks/measurement.py`, `commands/judge.py` |
| [stop-hook-flow.svg](stop-hook-flow.svg) | Activity diagram of the opt-in Stop hook. | `hook/entry.py` `handle` and `_decide` |
| [install-flow.svg](install-flow.svg) | Activity diagram of `sh ./install.sh`, including host selection, a dry run and uninstall. | `install.sh` |

`names.puml` holds the alias and label of every box, and `style.iuml` holds the shared look of the activity diagrams. Both are local includes. The C4 pictures include the bundled `<C4/...>` library, never a web address.

## Render the pictures again

After changing a `.puml` file, run this from `docs/diagrams/`:

```sh
plantuml -tsvg context.puml container.puml component-cli.puml check-flow.puml stop-hook-flow.puml install-flow.puml
```

Commit the source and the SVG together.

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** changing or rendering an architecture picture.
- **Search terms:** diagrams, PlantUML, C4, context, container, component, activity diagram, SVG
