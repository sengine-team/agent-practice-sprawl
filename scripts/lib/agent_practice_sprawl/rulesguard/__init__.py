"""The opt-in PreToolUse hook that denies hand edits to generated rule files.

``agent-practice-sprawl rules generate`` writes the files under ``.agent-practice-sprawl/rules/`` from the
charters in ``agent-practice-sprawl.toml``, so a rule is widened only by changing a charter.
The hook denies an edit tool, a Codex patch, or a shell redirect or ``tee``
that writes there, in a repo with the Stop hook's opt-in marker. It is silent
for every other call, and on any error of its own it allows the call and logs.
"""
