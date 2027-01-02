---
name: clean-room
description: Use when a needed library's license rules out copying or vendoring, or when building from another project's documentation. Not for ordinary code editing or permissive-licensed dependencies you can install directly.
---

# Rebuild a feature from documentation without copying the source

A clean room builds a feature that behaves like an existing project without using that project's
code. Use it when the license rules out copying or vendoring (GPL, AGPL, source-available terms), or
when the owner wants a rewrite from public documentation. The result is only trustworthy if the
comparison in step 3 runs and leaves no unresolved cross-tree matches or notices, or the
configuration-only exception below applies.

No model can prove it never saw the upstream code in training. Keeping the agents away from the
source lowers the risk, and it does not remove it. That is why step 3 is required.

## Step 1: Write the spec from documentation and behaviour only

A spec-writer agent reads the project's public documentation and observes how it behaves. It does
not open the project's source, plugin definitions, test fixtures or code snippets. It records every
URL it read, in the order it read them, plus the date and the documentation version. If a page
links to source files, it notes that it did not follow the link.

The spec describes what the feature does: inputs, outputs, thresholds, defaults, error cases. It
does not describe how the upstream code does it.

For example, suppose the documented interface takes counts from the last line of
a command's standard output. Give the implementer two observations. When the
command prints `warming up` followed by `{"a": 3, "b": 0}` and exits successfully,
the result includes both keys, including the zero. When it prints `{"a": 1}`
followed by `not json at all`, the measurement is unavailable. Reading the last
valid JSON object would tolerate trailing chatter, but it would also accept an
earlier, possibly incomplete measurement. Specify the final-line rule and leave
the choice of JSON parser to the implementer.

## Step 2: Build from the spec alone

A separate implementer agent gets the spec and nothing else. Its prompt forbids fetching or reading
the upstream source, including through a package page, a mirror or a search result. It does not get
the spec writer's notes or the URL list. Where the spec is silent, it makes its own choice and
records the choice, and does not go looking in the upstream project.

## Step 3: Compare the result with upstream

This step is the only one that can show copying, so do not skip it. A third party runs it, usually
the controller, and never the implementer. The implementer gets back only our file paths and line
ranges that matched. It never sees upstream text, and it rewrites the matching code from the spec
alone.

1. Make a scratch checkout of upstream outside every repo, for example in a temporary directory.
2. Run jscpd, the copy-detection tool, across our folder and the checkout. This is the code
   comparison:
   `npx --yes jscpd@5.4.3 --min-lines 6 --min-tokens 30 --reporters json --output <scratch dir> <our folder> <upstream checkout>`
3. Run ScanCode on a scratch copy of our folder, never inside a repo. Scan the folder, not a list of
   files:
   `uvx --python 3.12 --with pluggy==1.5.0 --from scancode-toolkit==32.5.0 scancode --copyright --license --json-pp <scratch>/scancode.json <our folder>`
   ScanCode finds only license notices and copyright lines in our files. It compares nothing with
   upstream.

Both outputs go to scratch first. After the run is final, copy them into the `clean-room/` record.

A jscpd match counts as copying only when it pairs a file in our folder with a file in the upstream
checkout. jscpd also reports duplicates inside one side, such as two of our files that share a
block; those are not copying, so leave them out. A license notice or foreign copyright line from
ScanCode also counts. Rewrite the matching code from the spec, then run step 3 again until nothing
matches. Do not argue a cross-pair match away as a coincidence or as the only natural way to write
it.

### Decide which finding needs a rewrite

The repository's jscpd fixture reports an eight-line match between
`/sample-root/src/a.py` and `/sample-root/src/b.py`. If `/sample-root` is our tree,
both ends belong to us. Keep the raw report and count zero cross-tree matches for
that pair. If the second path instead resolves into the upstream checkout, send
the implementer only our path and lines 1–8. A rewrite costs another comparison
run and keeps the upstream fragment out of the implementer's context.

Check notices separately. In the two-file ScanCode fixture, `smoke/a.py` has a
copyright line at line 1 and an MIT notice at line 2. `smoke/b.py` has neither.
Even with zero cross-tree matches, the first file needs a provenance check.
Preserve the notices and the report while investigating. If the file contains
upstream material, replace the affected implementation from the spec and rescan.
Deleting a notice would leave the provenance question unanswered.

## Step 4: Keep the record next to the code

Put a `clean-room/` folder next to the code. It holds:

- the spec,
- the list of URLs the spec writer read,
- the jscpd and ScanCode output from the final comparison run, copied from scratch,
- `attestation.md`, when the attestation exception applies.

Anyone who later asks where the code came from can answer from that folder.

## When the code only configures other tools

Skip the jscpd comparison only when the owner or the controller decides the new code mostly
configures other tools. Such code has no matching logic to find, so the comparison shows nothing.
Still run ScanCode and keep its output.

Write an attestation in `clean-room/attestation.md`. It gives the spec's sources, says who opened
what, includes ScanCode's output for our files, and states plainly anything the records do not
establish.
