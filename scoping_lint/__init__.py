"""Package entry point for the scoping lint.

Importing this package registers the check with Django's system check framework
**only when :func:`register_django_check` is called explicitly**. Nothing imports
it implicitly, so ``manage.py check`` output is unchanged and the build is not
affected by this rule shipping today.

Two ways to run it:

    python -m scoping_lint                     # advisory report, always exits 0
    python -m scoping_lint --fail-on-new       # future gate behaviour
"""

from .checks import (  # noqa: F401
    CHECKED_METHODS,
    CROSS_STORE_SURFACES,
    Finding,
    IGNORE_FILE_TOKEN,
    IGNORE_TOKEN,
    MIN_JUSTIFICATION_CHARS,
    OptOut,
    REPORT_ONLY,
    RULE_BARE_OPT_OUT,
    RULE_UNSCOPED_ACCESS,
    SCOPED_MODULES,
    SCHEDULED_STORE_SCOPED_MODELS,
    baseline_refresh_command,
    build_model_index,
    find_file_opt_out,
    is_barre_opt_out,
    is_exempt,
    line_opt_out,
    run,
    scan_path,
    scan_source,
    summary_lines,
)
from .baseline import (  # noqa: F401
    DEFAULT_BASELINE_PATH,
    describe_baseline,
    diff_against_baseline,
    load_baseline,
    save_baseline,
)

__all__ = [
    "Finding",
    "OptOut",
    "REPORT_ONLY",
    "CHECKED_METHODS",
    "CROSS_STORE_SURFACES",
    "SCOPED_MODULES",
    "SCHEDULED_STORE_SCOPED_MODELS",
    "RULE_UNSCOPED_ACCESS",
    "RULE_BARE_OPT_OUT",
    "IGNORE_TOKEN",
    "IGNORE_FILE_TOKEN",
    "MIN_JUSTIFICATION_CHARS",
    "build_model_index",
    "find_file_opt_out",
    "is_barre_opt_out",
    "is_exempt",
    "line_opt_out",
    "run",
    "scan_path",
    "scan_source",
    "summary_lines",
    "baseline_refresh_command",
    "DEFAULT_BASELINE_PATH",
    "load_baseline",
    "save_baseline",
    "diff_against_baseline",
    "describe_baseline",
    "register_django_check",
    "main",
]


def register_django_check():
    """Register the rule as a Django system check and return the callable.

    Every finding is returned as a ``Warning``, never an ``Error``, so
    ``manage.py check`` cannot fail because of this rule. It is also not called
    at import time, for the same reason: nothing should start emitting
    warnings into someone else's ``manage.py check`` output without them
    asking.
    """
    from django.core import checks

    @checks.register(checks.Tags.security)
    def check_unscoped_store_access(app_configs, **kwargs):
        findings, scanned, missing = run()
        return [
            checks.Warning(
                "Unscoped access to a store-scoped model.",
                hint=(
                    "Scope it by store, or add a justified opt-out: "
                    "{} <why this access is safe>. Advisory only - see "
                    "scoping_lint/checks.py.".format(IGNORE_TOKEN)
                ),
                obj=finding,
                id=finding.rule,
            )
            for finding in findings
        ]

    return check_unscoped_store_access


def main(argv=None):
    from .cli import main as _main
    return _main(argv)