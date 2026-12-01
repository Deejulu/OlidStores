"""Baseline handling for the scoping lint.

The baseline exists so that enabling an advisory rule on a codebase that already
has the violations it describes does not turn the build red today. It records
what was already there, so that later reports can say what is **new** without
ever comparing against nothing.

Fingerprints, not line numbers
------------------------------
A baseline entry is keyed by ``path|rule|model|method|hash(source line)``, not
by line number. Line numbers move every time somebody edits a file above the
finding; a fingerprint survives that and still breaks when the offending code
itself changes, which is the moment the baseline should stop covering it.
"""

import json
import os

from .checks import Finding

__all__ = [
    "DEFAULT_BASELINE_PATH",
    "load_baseline",
    "save_baseline",
    "diff_against_baseline",
    "describe_baseline",
]

DEFAULT_BASELINE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "baseline.json"
)

BASELINE_VERSION = 1


def load_baseline(path=None):
    """Load a baseline file. A missing file is an empty baseline, not an error.

    Returns a dict with ``version``, ``generated``, ``reason`` and ``entries``
    (a list of finding dicts).
    """
    path = path or DEFAULT_BASELINE_PATH
    if not os.path.isfile(path):
        return {"version": BASELINE_VERSION, "generated": None, "reason": None, "entries": []}
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    data.setdefault("version", BASELINE_VERSION)
    data.setdefault("entries", [])
    return data


def save_baseline(findings, path=None, reason=None):
    """Write a baseline. Only ever called from an explicit CLI flag.

    Findings are sorted so that regenerating an unchanged codebase produces a
    byte-identical file and shows up as an empty diff in review.

    Entries are **deduplicated by fingerprint**. Because a fingerprint carries
    no line number, genuinely identical code appearing in two places collapses
    to one entry - which is the right outcome: the baseline records "this
    pattern is accepted as pre-existing", not "this exact line number", and one
    entry must survive a line-number shift elsewhere in the file.
    """
    path = path or DEFAULT_BASELINE_PATH

    seen = set()
    entries = []
    for finding in sorted(findings, key=lambda f: f.sort_key()):
        fingerprint = finding.fingerprint
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        entries.append(finding.as_dict())

    payload = {
        "version": BASELINE_VERSION,
        "generated": None,
        "reason": reason or "",
        "note": (
            "Pre-existing violations of the scoping lint, absorbed so that "
            "enabling it does not turn the build red. Entries are deduplicated "
            "by fingerprint and fingerprints deliberately exclude the line "
            "number. Regenerate deliberately with: python -m scoping_lint "
            "--write-baseline scoping_lint/baseline.json --reason \"...\""
        ),
        "entries": entries,
    }
    directory = os.path.dirname(os.path.abspath(path))
    if directory and not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return payload


def diff_against_baseline(findings, baseline):
    """Split ``findings`` into baselined and new.

    Returns ``(new, baselined)``. A finding is new when its fingerprint is not
    in the baseline. This is what a future CI gate would fail on.
    """
    known = {entry.get("fingerprint") for entry in (baseline or {}).get("entries", [])}
    known.discard(None)
    new = []
    baselined = []
    for finding in findings:
        (baselined if finding.fingerprint in known else new).append(finding)
    return new, baselined


def describe_baseline(baseline):
    """One-paragraph description of what the baseline currently absorbs."""
    entries = (baseline or {}).get("entries", [])
    if not entries:
        return "baseline is empty: every finding is new."

    by_rule = {}
    by_path = {}
    for entry in entries:
        by_rule[entry.get("rule", "?")] = by_rule.get(entry.get("rule", "?"), 0) + 1
        by_path[entry.get("path", "?")] = by_path.get(entry.get("path", "?"), 0) + 1

    lines = ["baseline absorbs {} pre-existing finding(s):".format(len(entries))]
    for rule in sorted(by_rule):
        lines.append("  {:<14} {}".format(rule, by_rule[rule]))
    lines.append("  by module:")
    for path in sorted(by_path):
        lines.append("  {:<14} {}".format(path, by_path[path]))
    reason = (baseline or {}).get("reason")
    if reason:
        lines.append("  reason: {}".format(reason))
    return "\n".join(lines)