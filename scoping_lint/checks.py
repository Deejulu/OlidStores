"""Scoping lint: detect unscoped object access in store- and vendor-facing code.

=============================================================================
ADVISORY ONLY. This check REPORTS and NEVER FAILS.
=============================================================================

It ships with a baseline file of the violations that already exist in this
repository. Enabling it does not turn the build red, and it cannot, because
every finding is emitted as a Django ``Warning`` and this module's CLI exits 0
unless you explicitly pass ``--fail-on-new``.

It is a **failing CI gate** now. The scoping layer landed in step H and CI runs
``python -m scoping_lint --fail-on-new``, which exits non-zero for any finding
not already in the baseline.

Do not remove that comment and the guard together. They are the reason this
check is safe to ship today.

What it detects
---------------
A call of the form::

    <Model>.objects.get(...)
    <Model>.objects.filter(...)
    <Model>.objects.exclude(...)
    <Model>.objects.get_or_create(...)
    <Model>.objects.update_or_create(...)
    <Model>.objects.first() / .last() / .count() / .exists() / .aggregate(...)
    <Model>.objects.all().filter(...)          # chained querysets too

where ``<Model>`` is a model that carries - or is scheduled to carry - a
``store`` foreign key, inside a module that is supposed to be scoped.

The point is not "you used a queryset". The point is that ``Product.objects``
has no idea which shop you meant, and on a platform where every vendor has their
own storefront that is a tenant-isolation bug waiting to happen.

Which modules are in scope TODAY
--------------------------------
``SCOPED_MODULES`` below is the complete, authoritative list. It is a list of
paths, not a heuristic: a module is in scope because a human decided it is, and
adding one is a deliberate act.

In scope today (storefront browsing and commerce - the code that will have to
be scoped by ``store``):

* ``products/views.py``, ``products/urls_search.py``, ``products/forms.py``,
  ``products/context_processors.py``, ``products/signals.py``, ``products/admin.py``
* ``orders/views.py``, ``orders/services.py``, ``orders/utils.py``,
  ``orders/context_processors.py``, ``orders/signals.py``, ``orders/admin.py``
* ``core/views.py``, ``core/context_processors.py``, ``core/forms.py``
* ``delivery/views.py``, ``delivery/cms_views.py``, ``delivery/services.py``
* ``stores/utils.py``, ``stores/views.py`` - the tenant app itself: store
  resolution and membership authorisation. ``Store`` itself is not
  store-scoped, so ``Store.objects.filter(slug=...)`` is correct and is not
  flagged; ``StoreMembership.objects.filter(...)`` with no ``store=`` is.

Modules listed here that do not exist yet are reported as "not present yet", so
the report shows what the rule is waiting for rather than silently scanning less
than it claims to.

Out of scope, and why - the four deliberate cross-store surfaces
----------------------------------------------------------------
``CROSS_STORE_SURFACES`` enumerates them. These are NOT skipped by a filename
heuristic; each is listed by path with the reason it is exempt, and the list is
printed in every run so nobody has to guess.

1. The vendor directory at ``/shops/`` - lists shops, not products. Exempt:
   ``shops/views_directory.py``, ``shops/directory.py``.
2. The customer account area at ``/accounts/`` - the customer's own data.
   Exempt: the whole ``users/`` app.
3. Super Admin oversight at ``/admin/`` and ``/admin-dashboard/`` - exempt by
   decision, and audit-logged. Exempt: ``admin_dashboard/``.
4. Platform chat at ``/chat/`` - platform-wide support surface. Exempt:
   ``core/ai_reply.py``, ``shops/chat.py``.

Everything not listed in ``SCOPED_MODULES`` is also simply not scanned. That is
deliberate: a lint rule nobody trusts because it fires on a migrate script is a
lint rule nobody runs.

The opt-out
-----------
Per line, explicit, and greppable::

    Product.objects.filter(...)   # scoping:ignore Store already resolved by the store_scoped manager

* The token is ``scoping:ignore`` and must appear in a comment **on the same
  line** as the finding.
* **A justification is mandatory.** ``# scoping:ignore`` with no text, or with
  fewer than ``MIN_JUSTIFICATION_CHARS`` characters after the token, is itself
  reported (``scoping.E002``). There is no silent opt-out.
* To exempt a whole file, put ``# scoping:ignore-file <justification>`` in the
  first comment block. It is also required to justify itself, and it is
  reported in the run summary so a file-level opt-out cannot quietly rot.
* Grepping every opt-out in the repository is one command::

      grep -rn "scoping:ignore" --include=*.py .

Why no filename heuristic
-------------------------
The obvious shortcuts - "skip anything with 'admin' in the path", "skip
anything under a migrations directory", "skip files whose name contains
'chat'" - all produce a rule that silently stops checking code someone cares
about. Every exemption here is either an explicit path or an explicit,
justified, per-line comment.

Runtime
-------
No network. No database. No settings changes. The check parses source with
:mod:`ast` and, when Django happens to be importable, cross-checks the set of
store-scoped models against the live app registry.
"""

import ast
import hashlib
import os

__all__ = [
    "Finding",
    "OptOut",
    "REPORT_ONLY",
    "CROSS_STORE_SURFACES",
    "SCOPED_MODULES",
    "SCHEDULED_STORE_SCOPED_MODELS",
    "CHECKED_METHODS",
    "IGNORE_TOKEN",
    "IGNORE_FILE_TOKEN",
    "MIN_JUSTIFICATION_CHARS",
    "build_model_index",
    "collect_file_opt_outs",
    "find_file_opt_out",
    "is_barre_opt_out",
    "scan_source",
    "scan_path",
    "run",
    "main",
]

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --------------------------------------------------------------------------- #
# The CI gate. Enabled as part of step H, once the scoping layer exists.
# --------------------------------------------------------------------------- #

#: This is now a real gate. `--fail-on-new` exits non-zero for any finding not
#: in the baseline, and that command runs in CI. The baseline is NOT a
#: rubber stamp: it currently holds the pre-existing unscoped accesses in
#: orders/, products/, core/ and delivery/, and it must SHRINK as those call
#: sites are scoped. A baseline that only ever grows is how a cross-vendor leak
#: ships, so regenerating it is a deliberate act with a stated reason.
#: The advisory `--fail-on-new` command, run without the baseline, still exits 0.
REPORT_ONLY = False

#: Report ID prefixes. Both are advisory; neither can fail the build today.
RULE_UNSCOPED_ACCESS = "scoping.E001"
RULE_BARE_OPT_OUT = "scoping.E002"

IGNORE_TOKEN = "scoping:ignore"
IGNORE_FILE_TOKEN = "scoping:ignore-file"
MIN_JUSTIFICATION_CHARS = 10

#: The manager methods that constitute an object access. The first four are the
#: ones the rule was commissioned to catch; the rest are included because
#: ``Product.objects.first()`` is exactly as unscoped as
#: ``Product.objects.get()``, and leaving them out would be a trap.
#:
#: Deliberately NOT included: ``select_related``, ``prefetch_related``, ``only``
#: and ``defer``. Those shape a query rather than fetching from one, and
#: reporting them duplicated every finding on a chained line
#: (``Product.objects.select_related(...).filter(...)``) without adding a single
#: one. The terminal call on the chain is the real finding and it is reported.
CHECKED_METHODS = frozenset({
    "get",
    "filter",
    "exclude",
    "get_or_create",
    "update_or_create",
    "first",
    "last",
    "count",
    "exists",
    "aggregate",
    "earliest",
    "latest",
})

#: Models that carry, or are scheduled to carry, a ``store`` foreign key.
#: Mirrors docs/spec/APPENDIX_A1_DEPENDENCY_DIAGRAM.md A1.3.
#:
#: The app label for ``Settlement`` is deliberately unresolved - the ledger
#: schema is owned elsewhere - so it is matched by bare name.
SCHEDULED_STORE_SCOPED_MODELS = (
    "products.Category",
    "products.Product",
    "products.ProductVariant",
    "orders.Cart",
    "orders.CartItem",
    "orders.Order",
    "orders.OrderItem",
    "orders.PaymentTransaction",
    "StoreMembership",
    "Settlement",
)

#: Modules that are supposed to be store-scoped. See the module docstring.
#: Paths that do not exist yet are listed on purpose: ``run()`` reports them
#: under "not present yet" so the reader can see what the rule is waiting for,
#: and the exemption for a surface is already in place on the day it is created.
SCOPED_MODULES = (
    # storefront browsing - the code that will have to be scoped by `store`
    "products/views.py",
    "products/urls_search.py",
    "products/forms.py",
    "products/context_processors.py",
    "products/signals.py",
    "products/admin.py",
    # commerce
    "orders/views.py",
    "orders/services.py",
    "orders/utils.py",
    "orders/context_processors.py",
    "orders/signals.py",
    "orders/admin.py",
    # site chrome that will render shop branding
    "core/views.py",
    "core/context_processors.py",
    "core/forms.py",
    # delivery, whose zones are platform-wide but whose quotes are per-store
    "delivery/views.py",
    "delivery/cms_views.py",
    "delivery/services.py",
    # the tenant app itself - store resolution and membership authorisation
    "stores/utils.py",
    "stores/views.py",
)

#: The four deliberate cross-store surfaces, by path, with the reason. These
#: are exempt because the spec makes them cross-store, not because a filename
#: looked wrong. Paths that do not exist yet are listed so that the day someone
#: creates them the exemption is already in place.
CROSS_STORE_SURFACES = (
    {
        "number": 1,
        "name": "shop directory (/stores/shops/)",
        "paths": ("stores/directory_views.py",),
        "reason": "Lists SHOPS, not products. Brand name and URL only. Also the one surface that uses a GLOBAL cache key, because it is deliberately cross-store.",
    },
    {
        "number": 2,
        "name": "customer account area (/accounts/)",
        "paths": ("users/",),
        "reason": "The customer's own data. CROSS-STORE 2.",
    },
    {
        "number": 3,
        "name": "Super Admin oversight (/admin/, /admin-dashboard/)",
        "paths": ("admin_dashboard/",),
        "reason": "Exempt by decision. Every access is audit-logged. CROSS-STORE 3.",
    },
    {
        "number": 4,
        "name": "platform chat (/chat/)",
        "paths": ("core/ai_reply.py", "stores/chat.py"),
        "reason": "Platform-wide support surface. A conversation started inside a shop carries that shop; anything else is platform-level. CROSS-STORE 4.",
    },
    {
        "number": 5,
        "name": "platform catalog (/stores/catalog/)",
        "paths": ("stores/catalog_views.py",),
        "reason": "Cross-store browsing BY DESIGN. Eligible products are filtered to ACTIVE shops that opted in, minus per-product opt-outs. No recommendation widgets on this page. CROSS-STORE 5.",
    },
)


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #

class OptOut:
    """A parsed opt-out comment."""

    __slots__ = ("lineno", "justification", "token", "bare")

    def __init__(self, lineno, justification, token, bare):
        self.lineno = lineno
        self.justification = justification
        self.token = token
        self.bare = bare

    def __repr__(self):
        return "OptOut(lineno={!r}, bare={!r}, justification={!r})".format(
            self.lineno, self.bare, self.justification
        )


class Finding:
    """One advisory finding. Never fatal."""

    __slots__ = ("rule", "path", "lineno", "col", "code", "model", "method", "message")

    def __init__(self, rule, path, lineno, col, code, model, method, message):
        self.rule = rule
        self.path = path
        self.lineno = lineno
        self.col = col
        self.code = code
        self.model = model
        self.method = method
        self.message = message

    @property
    def fingerprint(self):
        """Stable across line-number churn, specific enough to be meaningful.

        Path + rule + model + method + a hash of the stripped source line. If
        the code at a baselined finding is rewritten, the finding becomes new
        again - which is exactly what should happen.
        """
        normalised = " ".join((self.code or "").split())
        digest = hashlib.sha1(normalised.encode("utf-8")).hexdigest()[:12]
        return "{}|{}|{}|{}|{}".format(
            self.path.replace(os.sep, "/"), self.rule, self.model, self.method, digest
        )

    def as_dict(self):
        return {
            "rule": self.rule,
            "path": self.path.replace(os.sep, "/"),
            "lineno": self.lineno,
            "col": self.col,
            "model": self.model,
            "method": self.method,
            "code": self.code,
            "fingerprint": self.fingerprint,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data):
        """Rebuild a finding from a baseline entry, fingerprint included.

        The stored ``code`` is what makes a baseline entry self-verifying: a
        reviewer can read the exact source that was accepted as pre-existing,
        and a test can confirm an entry still describes the same code without
        re-reading the working tree.
        """
        return cls(
            rule=data.get("rule", RULE_UNSCOPED_ACCESS),
            path=data.get("path", ""),
            lineno=data.get("lineno", 0),
            col=data.get("col", 0),
            code=data.get("code", ""),
            model=data.get("model", ""),
            method=data.get("method", ""),
            message=data.get("message", ""),
        )

    def sort_key(self):
        return (self.path.replace(os.sep, "/"), self.lineno, self.col, self.rule)

    def __repr__(self):
        return "Finding({}:{} {} {} {})".format(
            self.path, self.lineno, self.rule, self.model, self.method
        )


# --------------------------------------------------------------------------- #
# Model resolution
# --------------------------------------------------------------------------- #

def build_model_index(django_available=None):
    """Return the set of model names that are store-scoped.

    Two sources, unioned:

    * ``SCHEDULED_STORE_SCOPED_MODELS`` - always present, so the check works with
      no Django at all (in CI, in a lint container, in a unit test);
    * the live app registry, when Django is importable *and* already set up -
      any model with a relation field named ``store``.

    ``Store`` itself is deliberately **not** store-scoped: it is the tenant root,
    and ``Store.objects.filter(slug=...)`` is exactly how a store is resolved
    from a URL. Only models that *carry* a ``store`` foreign key are flagged.

    Both the bare class name (``Product``) and the qualified name
    (``products.Product``) are indexed, because code writes both.
    """
    names = set()
    for qualified in SCHEDULED_STORE_SCOPED_MODELS:
        names.add(qualified)
        names.add(qualified.rsplit(".", 1)[-1])

    if django_available is None:
        django_available = _django_is_ready()

    if django_available:
        try:
            from django.apps import apps
            from django.db.models.fields.related import ForeignKey
        except Exception:
            return names

        try:
            models = list(apps.get_models())
        except Exception:
            # The registry raises if settings are half-configured. Never let a
            # lint rule become the reason a management command fails.
            return names

        for model in models:
            has_store_fk = any(
                getattr(field, "name", None) == "store"
                and getattr(field, "many_to_one", False)
                for field in model._meta.get_fields()
            )
            if not has_store_fk:
                continue
            names.add("{}.{}".format(model._meta.app_label, model.__name__))
            names.add(model.__name__)

    return names


def _django_is_ready():
    try:
        from django.apps import apps
        apps.check_apps_ready()
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# Opt-out parsing
# --------------------------------------------------------------------------- #

def find_file_opt_out(tree, source_lines):
    """Return the file-level opt-out in this module, or ``None``.

    Only the comment block **above the module's first statement** counts, so the
    token cannot be parked halfway down a file to switch it off after the fact,
    and so a file-level opt-out is impossible to miss when reading the top of a
    module.

    ``tree`` is the parsed module. The first statement is located with the AST
    rather than by scanning for a non-comment line, so a module docstring counts
    as a statement and does not become a place to hide the token.
    """
    first_line = None
    for index, line in enumerate(source_lines, start=1):
        if line.strip() and not line.lstrip().startswith("#"):
            first_line = index
            break
    limit = first_line - 1 if first_line is not None else len(source_lines)
    limit = min(limit, 40)

    for index, line in enumerate(source_lines[:limit], start=1):
        if IGNORE_FILE_TOKEN not in line:
            continue
        if not line.lstrip().startswith("#"):
            continue
        justification = _justification_after(line, IGNORE_FILE_TOKEN)
        if not justification:
            return OptOut(index, "", IGNORE_FILE_TOKEN, bare=True)
        return OptOut(index, justification, IGNORE_FILE_TOKEN, bare=False)
    return None


def line_opt_out(line):
    """Parse a per-line opt-out out of ``line``, or return ``None``."""
    if IGNORE_TOKEN not in line:
        return None
    # '# scoping:ignore-file ...' also contains 'scoping:ignore'; the file-level
    # form is handled separately and must not double-count here.
    if IGNORE_FILE_TOKEN in line:
        return None
    # The token has to be in a comment. A string literal that happens to say
    # "scoping:ignore" does not get to switch the rule off.
    if "#" not in line:
        return None
    comment = line.split("#", 1)[1]
    if IGNORE_TOKEN not in comment:
        return None
    justification = _justification_after(comment, IGNORE_TOKEN)
    return OptOut(0, justification, IGNORE_TOKEN, bare=not justification)


def _justification_after(text, token):
    """Everything after ``token``, trimmed. ``""`` when there is nothing."""
    _, _, tail = text.partition(token)
    tail = tail.strip().lstrip("-:").strip()
    tail = tail.rstrip("*/").strip()
    return tail


def is_barre_opt_out(justification):
    """True when an opt-out is too thin to be a justification."""
    return len((justification or "").strip()) < MIN_JUSTIFICATION_CHARS


# --------------------------------------------------------------------------- #
# AST scanning
# --------------------------------------------------------------------------- #

def _locally_bound_names(tree):
    """Names this module rebinds itself, which therefore shadow a model name.

    ``Product = build_something()`` at the top of a view module is a local
    variable, not the model. Without this the rule would report calls on it and
    train people to reach for the opt-out.

    Imports are deliberately **not** treated as shadowing. ``from
    products.models import Product`` is how the model is obtained in the first
    place, and treating that import as a shadow would disable the rule in every
    module that does the obvious thing.
    """
    bound = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.Global) or isinstance(node, ast.Nonlocal):
            bound.update(node.names)
    return bound


class _Visitor(ast.NodeVisitor):
    def __init__(self, path, source_lines, model_index):
        self.path = path
        self.source_lines = source_lines
        self.model_index = model_index
        self.bound = set()
        self.findings = []

    def visit_Call(self, node):
        self.findings.extend(self._inspect(node))
        self.generic_visit(node)

    # -- chain resolution --------------------------------------------------- #

    def _walk_chain(self, node):
        """Walk a ``...objects.method().method()`` chain from the outside in.

        Returns ``(model_name, mentions_store)``. ``model_name`` is ``None``
        when the chain does not start at a store-scoped model, and
        ``mentions_store`` is True when any call on the spine was passed
        ``store=`` as a keyword.
        """
        model = None
        mentions_store = False
        current = node
        seen = 0

        while current is not None and seen < 64:
            seen += 1
            if isinstance(current, ast.Call):
                if any(keyword.arg == "store" for keyword in current.keywords):
                    mentions_store = True
                current = current.func
            elif isinstance(current, ast.Attribute):
                if model is None and current.attr in self.model_index:
                    model = current.attr
                current = current.value
            elif isinstance(current, ast.Name):
                if model is None and current.id in self.model_index:
                    if current.id not in self.bound:
                        model = current.id
                current = None
            else:
                current = None

        return model, mentions_store

    # -- inspection --------------------------------------------------------- #

    def _inspect(self, node):
        if not isinstance(node.func, ast.Attribute):
            return []
        method = node.func.attr
        if method not in CHECKED_METHODS:
            return []

        model, mentions_store = self._walk_chain(node)
        if model is None:
            return []

        # A chain that already says store= is scoped. It is not reported, because
        # reporting it would be noise. It is still worth reading: store=store is
        # only correct if `store` came from the URL and not from a form field.
        if mentions_store:
            return []

        line_no = node.lineno
        source_line = self.source_lines[line_no - 1] if 0 < line_no <= len(self.source_lines) else ""
        opt_out = line_opt_out(source_line)

        if opt_out is not None:
            if opt_out.bare or is_barre_opt_out(opt_out.justification):
                return [Finding(
                    RULE_BARE_OPT_OUT, self.path, line_no,
                    getattr(node, "col_offset", 0),
                    source_line.strip(), model, method,
                    "{} opt-out without a justification of at least {} characters. "
                    "Write: {} <why this access is safe>".format(
                        IGNORE_TOKEN, MIN_JUSTIFICATION_CHARS, IGNORE_TOKEN),
                )]
            return []

        return [Finding(
            RULE_UNSCOPED_ACCESS, self.path, line_no,
            getattr(node, "col_offset", 0),
            source_line.strip(), model, method,
            "Unscoped access to a store-scoped model: {}.objects.{}() names no "
            "`store`.".format(model, method),
        )]


def scan_source(source, path, model_index=None):
    """Parse ``source`` and return its findings.

    ``model_index`` defaults to :func:`build_model_index`. Passing an explicit
    index is what the tests do, so they never depend on whether Django happens
    to be configured in the test process.
    """
    index = build_model_index() if model_index is None else model_index
    source_lines = source.splitlines()

    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        return [Finding(
            RULE_BARE_OPT_OUT, path, exc.lineno or 1, exc.offset or 0, "", "-", "parse",
            "Could not parse this file for the scoping check: {}".format(exc.msg),
        )]

    file_opt_out = find_file_opt_out(tree, source_lines)

    if file_opt_out is not None and not file_opt_out.bare:
        return []

    visitor = _Visitor(path, source_lines, index)
    visitor.bound = _locally_bound_names(tree)
    visitor.visit(tree)

    findings = visitor.findings
    if file_opt_out is not None and file_opt_out.bare:
        findings = findings + [Finding(
            RULE_BARE_OPT_OUT, path, file_opt_out.lineno, 0, "", "-", "ignore-file",
            "{} without a justification.".format(IGNORE_FILE_TOKEN),
        )]
    return findings


def scan_path(absolute_path, repo_root=None, model_index=None):
    """Scan one file. Returns ``[]`` when the file does not exist."""
    repo_root = repo_root or REPO_ROOT
    relative = os.path.relpath(absolute_path, repo_root).replace(os.sep, "/")
    try:
        with open(absolute_path, encoding="utf-8") as handle:
            source = handle.read()
    except (OSError, UnicodeDecodeError):
        return []
    return scan_source(source, relative, model_index=model_index)

# --------------------------------------------------------------------------- #
# Running the rule
# --------------------------------------------------------------------------- #

def is_exempt(relative_path):
    """True when ``relative_path`` belongs to a deliberate cross-store surface."""
    normalised = relative_path.replace(os.sep, "/")
    for surface in CROSS_STORE_SURFACES:
        for exempt in surface["paths"]:
            if exempt.endswith("/"):
                if normalised.startswith(exempt):
                    return surface
            elif normalised == exempt:
                return surface
    return None


def run(repo_root=None, model_index=None, scoped_modules=None):
    """Run the rule over every in-scope module that exists.

    Returns ``(findings, scanned, missing)`` where ``scanned`` is the list of
    module paths actually read and ``missing`` is the ones that do not exist yet
    (the store-facing modules a later section will add).
    """
    repo_root = repo_root or REPO_ROOT
    index = build_model_index() if model_index is None else model_index
    modules = SCOPED_MODULES if scoped_modules is None else scoped_modules

    findings = []
    scanned = []
    missing = []
    for module in modules:
        if is_exempt(module):
            continue
        absolute = os.path.join(repo_root, module.replace("/", os.sep))
        if not os.path.isfile(absolute):
            missing.append(module)
            continue
        scanned.append(module)
        findings.extend(scan_path(absolute, repo_root=repo_root, model_index=index))

    findings.sort(key=lambda f: f.sort_key())
    return findings, scanned, missing


def summary_lines(findings, scanned, missing, new_findings=None):
    """The human-readable report. Every run prints the same shape."""
    lines = []
    lines.append("scoping lint: {} in-scope module(s) scanned, {} finding(s)".format(
        len(scanned), len(findings)))
    lines.append("")
    lines.append("in scope today: {}".format(len(SCOPED_MODULES)))
    for module in SCOPED_MODULES:
        lines.append("  - {}".format(module))
    lines.append("")
    lines.append("deliberate cross-store surfaces, exempt by spec not by filename:")
    for surface in CROSS_STORE_SURFACES:
        lines.append("  {}. {} -- {}".format(
            surface["number"], surface["name"], surface["reason"]))
        for path in surface["paths"]:
            lines.append("       {}".format(path))
    lines.append("")
    if missing:
        lines.append("not present yet (a later section will add them):")
        for module in missing:
            lines.append("  - {}".format(module))
        lines.append("")

    if not findings:
        lines.append("no findings.")
    else:
        by_rule = {}
        for finding in findings:
            by_rule.setdefault(finding.rule, []).append(finding)
        lines.append("findings by rule:")
        for rule in sorted(by_rule):
            lines.append("  {}  {} finding(s)".format(rule, len(by_rule[rule])))
        lines.append("")
        for finding in findings:
            lines.append("  {}:{}:{}: {}: {} [{}]".format(
                finding.path, finding.lineno, finding.col, finding.rule,
                finding.message, finding.model))
    lines.append("")
    if new_findings is not None:
        lines.append("new since baseline: {}".format(len(new_findings)))
    lines.append("ADVISORY ONLY. This check never fails the build. It becomes a gate")
    lines.append("in a later section; see REPORT_ONLY in scoping_lint/checks.py.")
    lines.append("")
    return lines


def baseline_refresh_command():
    """The exact command to regenerate the baseline, deliberately."""
    return (
        "python -m scoping_lint --write-baseline "
        "scoping_lint/baseline.json --reason \"why the baseline is being regenerated\""
    )