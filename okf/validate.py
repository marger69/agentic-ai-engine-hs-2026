"""Validate an OKF bundle and print a report.

    python -m okf.validate [ROOT] [--strict]

ROOT defaults to $OKF_ROOT, else <repo>/knowledge. Exit code: 0 OK, 1 errors (with
--strict also warnings), 2 bundle root not found.
"""

import argparse
import sys
from collections import Counter

from okf.index import UNTYPED_LINK, OkfIndex, load_index


def format_report(index: OkfIndex) -> str:
    """Human-readable summary of the index and all issues."""
    concepts = index.concepts.values()
    types = Counter(c.type for c in concepts)
    statuses = Counter(c.status or "no-status" for c in concepts)
    links = [link for links in index.outgoing.values() for link in links]
    typed = sum(1 for link in links if link.link_type != UNTYPED_LINK)
    severities = Counter(i.severity for i in index.issues)
    bundle = index.bundle
    meta = " · ".join(
        part
        for part in (
            f"okf_version {bundle.okf_version}" if bundle.okf_version else "no okf_version",
            f'"{bundle.title}"' if bundle.title else "",
            bundle.license or "",
        )
        if part
    )
    orphans = sorted(cid for cid in index.concepts if cid not in index.incoming)
    lines = [
        f"OKF bundle  {index.root}",
        f"            {meta}",
        f"Concepts    {len(index.concepts)}  ("
        + ", ".join(f"{t} {n}" for t, n in sorted(types.items()))
        + ")",
        "Status      " + ", ".join(f"{s} {n}" for s, n in sorted(statuses.items())),
        f"Links       {len(links)} between concepts (typed {typed}, {UNTYPED_LINK} {len(links) - typed}),"
        f" {index.external_links} external",
        f"No incoming {', '.join(orphans) if orphans else '-'}",
        f"Issues      {severities['error']} errors, {severities['warning']} warnings,"
        f" {severities['info']} info",
    ]
    if index.issues:
        lines.append("")
        lines.extend(f"  {issue}" for issue in index.issues)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m okf.validate", description=__doc__.splitlines()[0])
    parser.add_argument("root", nargs="?", help="bundle directory (default: $OKF_ROOT or <repo>/knowledge)")
    parser.add_argument("--strict", action="store_true", help="fail on warnings, too")
    args = parser.parse_args(argv)
    try:
        index = load_index(args.root)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(format_report(index))
    failed = bool(index.issues_of("error")) or (args.strict and bool(index.issues_of("warning")))
    print(f"\nResult: {'FAILED' if failed else 'OK'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
