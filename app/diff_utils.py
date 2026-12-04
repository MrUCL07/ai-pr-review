"""Helpers for working with GitHub unified-diff patches.

GitHub only accepts inline review comments on lines that appear in the diff,
so we need to know exactly which new-file line numbers are "commentable".
"""
import re

HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def commentable_lines(patch: str) -> set[int]:
    """Return the new-file line numbers that appear in the patch (added or context)."""
    lines: set[int] = set()
    new_line = None
    for raw in patch.splitlines():
        match = HUNK_HEADER.match(raw)
        if match:
            new_line = int(match.group(1))
            continue
        if new_line is None or raw.startswith("\\"):  # "\ No newline at end of file"
            continue
        if raw.startswith("-"):
            continue  # removed lines don't exist in the new file
        lines.add(new_line)
        new_line += 1
    return lines


def annotate_patch(patch: str) -> str:
    """Prefix each line with its new-file line number so the LLM can cite lines exactly.

    Example output:
          @@ -10,3 +10,4 @@
        10   def add(a, b):
        11 +     # TODO
              -     return a - b
        12 +     return a + b
    """
    out = []
    new_line = None
    for raw in patch.splitlines():
        match = HUNK_HEADER.match(raw)
        if match:
            new_line = int(match.group(1))
            out.append(f"      {raw}")
            continue
        if new_line is None or raw.startswith("\\"):
            out.append(f"      {raw}")
        elif raw.startswith("-"):
            out.append(f"      {raw}")
        else:
            out.append(f"{new_line:>5} {raw}")
            new_line += 1
    return "\n".join(out)
