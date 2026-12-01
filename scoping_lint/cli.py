"""Command line interface for the scoping lint.

    python -m scoping_lint                       # advisory report; exits 0
    python -m scoping_lint --new-only            # show only what is new
    python -m scoping_lint --write-baseline F    # regenerate the baseline
    python -m scoping_lint --fail-on-new         # future gate behaviour

The default invocation **always exits 0**. That is the whole point: an advisory
rule that fails CI gets deleted, and a deleted advisory rule protects nobody.

``--fail-on-new`` is the future gate. It is documented here and in
``checks.py`` and is deliberately not what any default invocation does.
"""

import argparse
import sys

from .baseline import (
    DEFAULT_BASELINE_PATH,
    describe_baseline,
    diff_against_baseline,
    load_baseline,
    save_baseline,
)
from .checks import baseline_refresh_command, run, summary_lines


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python -m scoping_lint",
        description="Advisory scoping lint. Reports, never fails, by default.",
    )
    parser.add_argument(
        "--baseline", default=DEFAULT_BASELINE_PATH,
        help="baseline file to compare against (default: %(default)s)",
    )
    parser.add_argument(
        "--write-baseline", metavar="PATH", default=None,
        help="regenerate the baseline at PATH and exit. Deliberate, never automatic.",
    )
    parser.add_argument(
        "--reason", default="",
        help="why the baseline is being regenerated. Stored in the file.",
    )
    parser.add_argument(
        "--new-only", action="store_true",
        help="print only findings that are not in the baseline",
    )
    parser.add_argument(
        "--show-baseline", action="store_true",
        help="print what the baseline currently absorbs",
    )
    parser.add_argument(
        "--fail-on-new", action="store_true",
        help=(
            "exit 1 when there are findings not in the baseline. "
            "THIS IS THE FUTURE CI GATE. Do not enable until the scoping layer "
            "has landed and the baseline has been regenerated deliberately."
        ),
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)

    findings, scanned, missing = run()

    if args.write_baseline:
        payload = save_baseline(findings, args.write_baseline, reason=args.reason)
        print("baseline written to {}".format(args.write_baseline))
        print("  {} finding(s) absorbed".format(len(payload["entries"])))
        if not args.reason:
            print("  WARNING: no --reason was given. The next person will not know")
            print("           why this baseline exists. Re-run with --reason.")
        print("")
        print("Review the diff before committing it. A baseline that changes in the")
        print("same commit as a feature is a baseline that hides the feature's bugs.")
        return 0

    baseline = load_baseline(args.baseline)
    new, baselined = diff_against_baseline(findings, baseline)

    if args.show_baseline:
        print(describe_baseline(baseline))
        print("")

    shown = new if args.new_only else findings
    for line in summary_lines(shown, scanned, missing, new_findings=new):
        print(line)

    print("baseline: {} ({} of {} findings baselined)".format(
        args.baseline, len(baselined), len(findings)))
    print(describe_baseline(baseline))
    print("")

    print("This is how to regenerate the baseline DELIBERATELY, after reviewing")
    print("that every new finding above is either fixed or consciously accepted:")
    print("")
    print("    " + baseline_refresh_command())
    print("")
    print("Do not run that on a Friday afternoon to make the report quiet.")

    if args.fail_on_new:
        if new:
            print("FAIL: {} finding(s) not in the baseline.".format(len(new)))
            return 1
        print("PASS: no findings outside the baseline.")
        return 0

    print("ADVISORY: exiting 0. Use --fail-on-new for the future gate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())