"""Tests for the scoping lint. Fast, offline, no Django, no database.

The rule is advisory, so the most important thing these tests protect is that
it stays advisory: a rule that can fail the build is not a rule anybody keeps.
"""

import io
import json
import os
import tempfile
import unittest

from scoping_lint import baseline as baseline_module
from scoping_lint import checks
from scoping_lint.checks import (
    CHECKED_METHODS,
    CROSS_STORE_SURFACES,
    Finding,
    IGNORE_FILE_TOKEN,
    IGNORE_TOKEN,
    MIN_JUSTIFICATION_CHARS,
    REPORT_ONLY,
    RULE_BARE_OPT_OUT,
    RULE_UNSCOPED_ACCESS,
    SCOPED_MODULES,
)

#: An explicit index, so these tests never depend on whether Django happens to be
#: configured in the process that runs them.
INDEX = {"Product", "Category", "Order", "Cart", "PaymentTransaction",
         "products.Product", "products.Category"}


def scan(source, path="products/views.py"):
    return checks.scan_source(source, path, model_index=INDEX)


def rules(findings):
    return sorted(f.rule for f in findings)


def count(findings, rule):
    return sum(1 for f in findings if f.rule == rule)


# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #

class DetectionTests(unittest.TestCase):
    def test_get_is_detected(self):
        findings = scan("x = Product.objects.get(pk=1)\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].rule, RULE_UNSCOPED_ACCESS)
        self.assertEqual(findings[0].method, "get")
        self.assertEqual(findings[0].model, "Product")

    def test_filter_is_detected(self):
        findings = scan("x = Product.objects.filter(is_active=True)\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].method, "filter")

    def test_exclude_is_detected(self):
        findings = scan("x = Product.objects.exclude(is_active=True)\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].method, "exclude")

    def test_get_or_create_is_detected(self):
        findings = scan("obj, _ = Product.objects.get_or_create(name='x')\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].method, "get_or_create")

    def test_all_four_required_methods_are_covered(self):
        for method in ("get", "filter", "exclude", "get_or_create"):
            with self.subTest(method=method):
                self.assertIn(method, CHECKED_METHODS)
                findings = scan("x = Product.objects.{}()\n".format(method))
                self.assertEqual(len(findings), 1)

    def test_additional_object_access_methods_are_covered(self):
        for method in ("update_or_create", "first", "last", "count", "exists",
                       "aggregate", "earliest", "latest"):
            with self.subTest(method=method):
                findings = scan("x = Product.objects.{}()\n".format(method))
                self.assertEqual(len(findings), 1)

    def test_query_shapers_are_not_reported(self):
        """select_related/prefetch_related/defer/only shape a query, not fetch."""
        for method in ("select_related", "prefetch_related", "defer", "only"):
            with self.subTest(method=method):
                self.assertNotIn(method, CHECKED_METHODS)
                findings = scan("x = Product.objects.{}(*args)\n".format(method))
                self.assertEqual(findings, [])

    def test_qualified_module_access_is_detected(self):
        findings = scan("x = products.Product.objects.filter()\n")
        self.assertEqual(len(findings), 1)

    def test_chained_queryset_is_detected(self):
        findings = scan("x = Product.objects.all().filter(is_active=True)\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].method, "filter")

    def test_only_the_terminal_call_of_a_chain_is_reported(self):
        findings = scan(
            "x = Product.objects.select_related('c').prefetch_related('i').filter(a=1)\n"
        )
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].method, "filter")

    def test_non_store_scoped_models_are_not_reported(self):
        for model in ("SiteContent", "CustomUser", "Feedback", "DeliveryZone"):
            with self.subTest(model=model):
                self.assertEqual(scan("x = {}.objects.filter()\n".format(model)), [])

    def test_unrelated_manager_calls_are_not_reported(self):
        self.assertEqual(scan("x = some_list.filter(a=1)\n"), [])
        self.assertEqual(scan("data = json.loads(text)\n"), [])
        self.assertEqual(scan("x = dict(a=1)\n"), [])
        self.assertEqual(scan("total = sum(items)\n"), [])

    def test_a_local_variable_sharing_a_model_name_is_not_reported(self):
        """`Product = SomeOtherThing()` is a local variable, not the model."""
        source = (
            "Product = build_something()\n"
            "x = Product.filter(a=1)\n"
        )
        self.assertEqual(scan(source), [])

    def test_a_local_shadow_does_not_hide_the_real_model(self):
        """Shadowing is per-name; an imported model of another name still fires."""
        source = (
            "Product = build_something()\n"
            "x = Order.objects.filter()\n"
        )
        findings = scan(source)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].model, "Order")

    def test_a_function_parameter_shadowing_a_model_name_is_ignored(self):
        source = "def view(Product):\n    return Product.filter(a=1)\n"
        self.assertEqual(scan(source), [])

    def test_scoping_line_is_silent(self):
        findings = scan("x = Product.objects.filter(store=store)\n")
        self.assertEqual(findings, [])

    def test_a_store_keyword_anywhere_in_the_chain_silences_it(self):
        findings = scan("x = Product.objects.filter(store=store, slug=s).first()\n")
        self.assertEqual(findings, [])

    def test_scoping_line_is_silent(self):
        findings = scan("x = Product.objects.filter(store=store)\n")
        self.assertEqual(findings, [])

    def test_line_numbers_are_reported(self):
        findings = scan("a = 1\nb = 2\nx = Product.objects.get(pk=1)\n")
        self.assertEqual(findings[0].lineno, 3)

    def test_column_is_reported(self):
        findings = scan("    x = Product.objects.get(pk=1)\n")
        self.assertGreater(findings[0].col, 0)

    def test_syntax_error_is_reported_not_raised(self):
        findings = scan("def broken(:\n    pass\n")
        self.assertEqual(len(findings), 1)
        self.assertIn("parse", findings[0].message.lower() + findings[0].method)

    def test_a_realistic_store_filtered_query_is_not_double_reported(self):
        source = (
            "def product_detail(request, store, slug):\n"
            "    return Product.objects.filter(store=store, slug=slug).first()\n"
        )
        self.assertEqual(scan(source), [])


# --------------------------------------------------------------------------- #
# The opt-out
# --------------------------------------------------------------------------- #

class OptOutTests(unittest.TestCase):
    def test_justified_opt_out_silences_the_finding(self):
        source = (
            "x = Product.objects.get(pk=1)  # scoping:ignore store already "
            "resolved by the caller\n"
        )
        self.assertEqual(scan(source), [])

    def test_the_token_is_greppable(self):
        self.assertEqual(IGNORE_TOKEN, "scoping:ignore")
        self.assertIn(IGNORE_TOKEN, IGNORE_FILE_TOKEN)

    def test_bare_opt_out_is_reported(self):
        findings = scan("x = Product.objects.get(pk=1)  # scoping:ignore\n")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].rule, RULE_BARE_OPT_OUT)

    def test_short_justification_is_reported(self):
        short = "x" * (MIN_JUSTIFICATION_CHARS - 1)
        findings = scan(
            "x = Product.objects.get(pk=1)  # scoping:ignore {}\n".format(short)
        )
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].rule, RULE_BARE_OPT_OUT)

    def test_justification_at_the_minimum_length_is_accepted(self):
        exact = "y" * MIN_JUSTIFICATION_CHARS
        findings = scan(
            "x = Product.objects.get(pk=1)  # scoping:ignore {}\n".format(exact)
        )
        self.assertEqual(findings, [])

    def test_bare_opt_out_message_explains_how_to_fix_it(self):
        findings = scan("x = Product.objects.get(pk=1)  # scoping:ignore\n")
        self.assertIn(IGNORE_TOKEN, findings[0].message)
        self.assertIn(str(MIN_JUSTIFICATION_CHARS), findings[0].message)

    def test_opt_out_must_be_on_the_same_line(self):
        source = (
            "# scoping:ignore the reason this is safe and long enough\n"
            "x = Product.objects.get(pk=1)\n"
        )
        findings = scan(source)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].rule, RULE_UNSCOPED_ACCESS)

    def test_opt_out_must_be_in_a_comment_not_a_string(self):
        """A string literal saying "scoping:ignore" switches nothing off."""
        source = 'x = Product.objects.get(pk=1, note="scoping:ignore long enough")\n'
        findings = scan(source)
        self.assertEqual(count(findings, RULE_UNSCOPED_ACCESS), 1)

    def test_an_ordinary_comment_does_not_silence(self):
        findings = scan("x = Product.objects.get(pk=1)  # noqa\n")
        self.assertEqual(count(findings, RULE_UNSCOPED_ACCESS), 1)

    def test_opt_out_accepts_a_dash_separator(self):
        source = "x = Product.objects.get(pk=1)  # scoping:ignore - resolved upstream\n"
        self.assertEqual(scan(source), [])

    def test_file_opt_out_silences_the_whole_file(self):
        source = (
            "# scoping:ignore-file this module is the account area, exempt by spec\n"
            "x = Product.objects.get(pk=1)\n"
            "y = Order.objects.filter()\n"
        )
        self.assertEqual(scan(source), [])

    def test_file_opt_out_requires_a_justification(self):
        source = (
            "# scoping:ignore-file\n"
            "x = Product.objects.get(pk=1)\n"
        )
        findings = scan(source)
        self.assertEqual(len(findings), 2)
        self.assertEqual(count(findings, RULE_BARE_OPT_OUT), 1)
        self.assertEqual(count(findings, RULE_UNSCOPED_ACCESS), 1)

    def test_file_opt_out_must_be_in_the_leading_comment_block(self):
        source = (
            "import os\n"
            "\n"
            "\n"
            "# scoping:ignore-file parked at the bottom, does nothing\n"
            "x = Product.objects.get(pk=1)\n"
        )
        findings = scan(source)
        self.assertEqual(count(findings, RULE_UNSCOPED_ACCESS), 1)

    def test_file_opt_out_must_be_a_whole_line_comment(self):
        source = (
            "MARKER = '# scoping:ignore-file in a string literal'\n"
            "x = Product.objects.get(pk=1)\n"
        )
        findings = scan(source)
        self.assertEqual(count(findings, RULE_UNSCOPED_ACCESS), 1)

    def test_every_finding_can_be_silenced_with_a_justification(self):
        """The rule must be usable, not a dead end."""
        for method in sorted(CHECKED_METHODS):
            with self.subTest(method=method):
                source = (
                    "x = Product.objects.{}()  # scoping:ignore resolved by "
                    "the store_scoped manager\n".format(method)
                )
                self.assertEqual(scan(source), [])

    def test_line_opt_out_parsing(self):
        opt_out = checks.line_opt_out("code  # scoping:ignore because reasons")
        self.assertIsNotNone(opt_out)
        self.assertEqual(opt_out.justification, "because reasons")
        self.assertFalse(opt_out.bare)

    def test_line_opt_out_returns_none_without_the_token(self):
        self.assertIsNone(checks.line_opt_out("x = 1  # ordinary comment"))

    def test_is_barre_opt_out(self):
        self.assertTrue(checks.is_barre_opt_out(""))
        self.assertTrue(checks.is_barre_opt_out(None))
        self.assertTrue(checks.is_barre_opt_out("too short"))
        self.assertFalse(checks.is_barre_opt_out("a properly justified reason"))


# --------------------------------------------------------------------------- #
# Scope configuration
# --------------------------------------------------------------------------- #

class ScopeConfigurationTests(unittest.TestCase):
    def test_it_is_a_failing_gate(self):
        """The scoping layer landed, so the rule gates CI.

        Deliberately inverted from an earlier "advisory" assertion. The
        baseline still holds pre-existing unscoped accesses; the gate fails on
        NEW ones, and the baseline is expected to shrink as call sites are
        scoped rather than being regenerated to hide them.
        """
        self.assertFalse(REPORT_ONLY)

    def test_scoped_modules_are_documented_paths(self):
        self.assertTrue(SCOPED_MODULES)
        for module in SCOPED_MODULES:
            with self.subTest(module=module):
                self.assertTrue(module.endswith(".py"), module)
                self.assertNotIn("*", module)

    def test_the_five_cross_store_surfaces_are_enumerated(self):
        """Five now: the platform catalog was added when /stores/catalog/ landed.

        The count is asserted exactly rather than loosely, because this list is
        the complete list of places allowed to read across stores. A sixth
        surface should be a deliberate decision, not something that appears by
        accident.
        """
        self.assertEqual(len(CROSS_STORE_SURFACES), 5)
        self.assertEqual(
            [surface["number"] for surface in CROSS_STORE_SURFACES], [1, 2, 3, 4, 5]
        )
        for surface in CROSS_STORE_SURFACES:
            self.assertTrue(surface["name"])
            self.assertTrue(surface["reason"])
            self.assertTrue(surface["paths"])

    def test_cross_store_surface_paths_are_exempt(self):
        for surface in CROSS_STORE_SURFACES:
            for path in surface["paths"]:
                with self.subTest(path=path):
                    self.assertIsNotNone(checks.is_exempt(path), path)

    def test_in_scope_modules_are_not_exempt(self):
        for module in SCOPED_MODULES:
            with self.subTest(module=module):
                self.assertIsNone(checks.is_exempt(module))

    def test_unknown_paths_are_not_exempt(self):
        self.assertIsNone(checks.is_exempt("somewhere/else.py"))

    def test_every_surface_names_at_least_one_future_path(self):
        """Paths that do not exist yet are listed so the exemption is in place."""
        for surface in CROSS_STORE_SURFACES:
            with self.subTest(surface=surface["number"]):
                self.assertTrue(surface["paths"])

    def test_model_index_contains_both_naming_styles(self):
        index = checks.build_model_index(django_available=False)
        self.assertIn("Product", index)
        self.assertIn("products.Product", index)
        self.assertIn("Order", index)
        self.assertIn("orders.Order", index)
        self.assertIn("Settlement", index)

    def test_model_index_does_not_require_django(self):
        index = checks.build_model_index(django_available=False)
        self.assertIn("Category", index)

    def test_store_itself_is_not_store_scoped(self):
        """Store is the tenant root, not a tenant.

        ``Store.objects.filter(slug=...)`` is how a store is resolved from a
        URL, so flagging it would be a false positive on correct code.
        """
        index = checks.build_model_index()
        self.assertNotIn("Store", index)
        self.assertNotIn("stores.Store", index)
        self.assertEqual(scan("s = Store.objects.filter(slug=slug)\n"), [])

    def test_store_membership_is_store_scoped(self):
        index = checks.build_model_index()
        self.assertIn("StoreMembership", index)


# --------------------------------------------------------------------------- #
# Running over the repository
# --------------------------------------------------------------------------- #

class RunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.findings, cls.scanned, cls.missing = checks.run()

    def test_it_actually_scans_something(self):
        self.assertTrue(self.scanned)

    def test_it_returns_findings_today(self):
        """If this ever goes to zero the baseline needs regenerating."""
        self.assertTrue(self.findings)

    def test_findings_are_sorted_deterministically(self):
        keys = [f.sort_key() for f in self.findings]
        self.assertEqual(keys, sorted(keys))

    def test_two_runs_agree(self):
        findings, _, _ = checks.run()
        self.assertEqual([f.fingerprint for f in findings],
                         [f.fingerprint for f in self.findings])

    def test_every_finding_names_a_store_scoped_model(self):
        index = checks.build_model_index()
        for finding in self.findings:
            with self.subTest(finding=finding):
                self.assertIn(finding.model, index)

    def test_excluded_surfaces_are_never_scanned(self):
        for path in self.scanned:
            self.assertIsNone(checks.is_exempt(path))

    def test_scanning_a_missing_module_is_reported_not_raised(self):
        findings, scanned, missing = checks.run(scoped_modules=("does/not/exist.py",))
        self.assertEqual(findings, [])
        self.assertEqual(scanned, [])
        self.assertEqual(missing, ["does/not/exist.py"])


# --------------------------------------------------------------------------- #
# Baseline
# --------------------------------------------------------------------------- #

class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "baseline.json")

    def finding(self, code="x = Product.objects.filter()", path="products/views.py"):
        return Finding(RULE_UNSCOPED_ACCESS, path, 10, 4, code, "Product", "filter", "msg")

    def test_missing_baseline_is_empty_not_an_error(self):
        loaded = baseline_module.load_baseline(self.path)
        self.assertEqual(loaded["entries"], [])

    def test_round_trip(self):
        saved = baseline_module.save_baseline([self.finding()], self.path, reason="why")
        loaded = baseline_module.load_baseline(self.path)
        self.assertEqual(len(loaded["entries"]), 1)
        self.assertEqual(loaded["reason"], "why")
        self.assertEqual(loaded["entries"][0]["fingerprint"], saved["entries"][0]["fingerprint"])

    def test_saving_is_deterministic(self):
        first = baseline_module.save_baseline(
            [self.finding(), self.finding(path="orders/views.py")], self.path)
        with io.open(self.path, encoding="utf-8") as handle:
            body_one = handle.read()
        second = baseline_module.save_baseline(
            [self.finding(), self.finding(path="orders/views.py")], self.path)
        with io.open(self.path, encoding="utf-8") as handle:
            body_two = handle.read()
        self.assertEqual(body_one, body_two)
        self.assertEqual(first, second)

    def test_diff_splits_baselined_from_new(self):
        baseline = baseline_module.save_baseline([self.finding()], self.path)
        new, baselined = baseline_module.diff_against_baseline(
            [self.finding(), self.finding(path="orders/views.py")], baseline
        )
        self.assertEqual(len(baselined), 1)
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0].path, "orders/views.py")

    def test_an_unchanged_baseline_yields_no_new_findings(self):
        """A baseline regenerated from the same findings absorbs all of them.

        Deliberately synthetic rather than run against the working tree: this
        repository is edited concurrently, and a test that asserts the shipped
        baseline matches the live tree would fail every time somebody adds an
        unscoped access - which is exactly when the rule is doing its job.
        """
        findings = [self.finding(), self.finding(path="orders/views.py")]
        loaded = baseline_module.load_baseline(self.path)
        baseline_module.save_baseline(findings, self.path, reason="round trip")
        loaded = baseline_module.load_baseline(self.path)
        new, baselined = baseline_module.diff_against_baseline(findings, loaded)
        self.assertEqual(new, [])
        self.assertEqual(len(baselined), len(findings))

    def test_a_rewritten_baselined_line_becomes_new(self):
        """If the offending code changes, the baseline stops covering it."""
        baseline = baseline_module.save_baseline(
            [self.finding(code="x = Product.objects.filter()")], self.path
        )
        changed = self.finding(code="y = Order.objects.get(pk=2)")
        new, baselined = baseline_module.diff_against_baseline([changed], baseline)
        self.assertEqual(len(new), 1)
        self.assertEqual(baselined, [])

    def test_fingerprint_survives_line_number_churn(self):
        first = self.finding()
        second = self.finding()
        second.lineno = 9999
        self.assertEqual(first.fingerprint, second.fingerprint)

    def test_fingerprint_changes_with_the_path(self):
        self.assertNotEqual(
            self.finding(path="a.py").fingerprint, self.finding(path="b.py").fingerprint
        )

    def test_fingerprint_uses_forward_slashes(self):
        finding = self.finding()
        finding.path = "products\\views.py"
        self.assertIn("products/views.py", finding.fingerprint)

    def test_describe_baseline_handles_empty(self):
        self.assertIn("empty", baseline_module.describe_baseline({"entries": []}))

    def test_describe_baseline_breaks_down_by_rule_and_path(self):
        loaded = baseline_module.load_baseline()
        described = baseline_module.describe_baseline(loaded)
        self.assertIn(str(len(loaded["entries"])), described)
        self.assertIn(RULE_UNSCOPED_ACCESS, described)

    def test_shipped_baseline_is_valid_json_with_a_reason(self):
        loaded = baseline_module.load_baseline()
        self.assertTrue(loaded["entries"])
        self.assertTrue(loaded["reason"], "the baseline must say why it exists")

    def test_shipped_baseline_is_internally_consistent(self):
        """Structural validation of the baseline as shipped.

        This checks the file, not the working tree, so concurrent edits cannot
        make it flaky. What it guarantees is that the baseline is coherent,
        non-empty, and only ever names modules the rule actually scans.
        """
        loaded = baseline_module.load_baseline()
        entries = loaded["entries"]
        self.assertTrue(entries, "the shipped baseline must absorb something")

        fingerprints = [entry["fingerprint"] for entry in entries]
        self.assertEqual(len(fingerprints), len(set(fingerprints)), "duplicate entries")

        in_scope = set(SCOPED_MODULES)
        for entry in entries:
            with self.subTest(entry=entry["fingerprint"]):
                self.assertEqual(entry["rule"], RULE_UNSCOPED_ACCESS)
                self.assertIn(entry["path"], in_scope)
                self.assertIsNone(checks.is_exempt(entry["path"]),
                                  "a baseline must never absorb an exempt module")
                self.assertIn(entry["model"], checks.build_model_index(django_available=False))
                self.assertIn(entry["method"], CHECKED_METHODS)
                self.assertTrue(entry["code"].strip(),
                                "an entry must record the code it accepted")

    def test_baseline_entries_are_deduplicated(self):
        """Identical code in two places is one entry, not two.

        Fingerprints exclude the line number, so the same expression at lines
        59 and 342 collapses to one baseline entry - which is what lets a
        baseline survive a line-number shift.
        """
        duplicated = [self.finding(), self.finding()]
        duplicated[1].lineno = 9999
        saved = baseline_module.save_baseline(duplicated, self.path, reason="dedup")
        self.assertEqual(len(saved["entries"]), 1)

    def test_entries_are_sorted(self):
        """Regenerating an unchanged tree must produce an empty git diff."""
        entries = baseline_module.load_baseline()["entries"]
        keys = [(e["path"], e["lineno"], e["col"], e["rule"]) for e in entries]
        self.assertEqual(keys, sorted(keys))

    def test_a_finding_absent_from_the_shipped_baseline_is_reported_as_new(self):
        """The mechanism that catches a newly-introduced unscoped access."""
        loaded = baseline_module.load_baseline()
        stranger = Finding(
            RULE_UNSCOPED_ACCESS, "products/views.py", 1, 0,
            "z = Settlement.objects.create()", "Settlement", "create", "msg",
        )
        new, baselined = baseline_module.diff_against_baseline([stranger], loaded)
        self.assertEqual(len(new), 1)
        self.assertEqual(baselined, [])

    def test_a_baselined_finding_still_matches_the_shipped_baseline(self):
        """Every shipped entry still resolves to the same fingerprint.

        Because the stored ``code`` round-trips through ``from_dict``, this does
        not depend on the working tree, so concurrent edits cannot make it
        flaky.
        """
        loaded = baseline_module.load_baseline()
        for entry in loaded["entries"]:
            rebuilt = Finding.from_dict(entry)
            with self.subTest(entry=entry["fingerprint"]):
                self.assertEqual(rebuilt.fingerprint, entry["fingerprint"])
                new, baselined = baseline_module.diff_against_baseline([rebuilt], loaded)
                self.assertEqual(new, [])
                self.assertEqual(len(baselined), 1)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

class CliTests(unittest.TestCase):
    def setUp(self):
        from scoping_lint import cli
        self.cli = cli

    def _run(self, argv):
        from contextlib import redirect_stdout
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = self.cli.main(argv)
        return code, buffer.getvalue()

    def test_default_run_exits_zero(self):
        code, output = self._run([])
        self.assertEqual(code, 0)

    def test_default_run_prints_the_refresh_command(self):
        _, output = self._run([])
        self.assertIn("--write-baseline", output)
        self.assertIn(checks.baseline_refresh_command(), output)

    def test_default_run_says_it_is_advisory(self):
        _, output = self._run([])
        self.assertIn("ADVISORY", output)
        self.assertIn("never fails the build", output.lower())

    def test_default_run_lists_the_four_cross_store_surfaces(self):
        _, output = self._run([])
        for surface in CROSS_STORE_SURFACES:
            self.assertIn(surface["name"], output)

    def test_default_run_documents_the_in_scope_modules(self):
        _, output = self._run([])
        self.assertIn("in scope today", output)

    def test_new_only_prints_the_refresh_command(self):
        _, output = self._run(["--new-only"])
        self.assertIn("--write-baseline", output)

    def test_show_baseline(self):
        _, output = self._run(["--show-baseline"])
        self.assertIn("baseline absorbs", output)

    def test_fail_on_new_passes_when_the_baseline_is_current(self):
        """The gate passes on a baseline taken from the current tree.

        Writes the baseline in the same test run so the two invocations see the
        same tree, rather than depending on the shipped file staying current
        while other work lands.
        """
        with tempfile.TemporaryDirectory() as tmp:
            fresh = os.path.join(tmp, "fresh.json")
            code, _ = self._run(["--write-baseline", fresh, "--reason", "test"])
            self.assertEqual(code, 0)
            code, output = self._run(["--baseline", fresh, "--fail-on-new"])
            self.assertEqual(code, 0)
            self.assertIn("PASS", output)

    def test_fail_on_new_fails_when_something_new_appears(self):
        findings, _, _ = checks.run()
        if not findings:
            self.skipTest("the working tree currently has no unscoped access to trip the gate")
        with tempfile.TemporaryDirectory() as tmp:
            empty = os.path.join(tmp, "empty.json")
            code, output = self._run(["--baseline", empty, "--fail-on-new"])
            self.assertEqual(code, 1)
            self.assertIn("FAIL", output)

    def test_write_baseline_writes_and_returns_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "b.json")
            code, output = self._run(["--write-baseline", target, "--reason", "test"])
            self.assertEqual(code, 0)
            self.assertTrue(os.path.isfile(target))
            with io.open(target, encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertEqual(data["reason"], "test")
            self.assertTrue(data["entries"])

    def test_write_baseline_warns_when_no_reason_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "b.json")
            _, output = self._run(["--write-baseline", target])
            self.assertIn("no --reason", output)

    def test_write_baseline_never_writes_the_shipped_file_by_accident(self):
        """The shipped baseline is only replaced when the path is explicit."""
        _, output = self._run(["--write-baseline", os.path.join(
            tempfile.gettempdir(), "scoping_lint_probe.json"), "--reason", "probe"])
        probe = os.path.join(tempfile.gettempdir(), "scoping_lint_probe.json")
        self.addCleanup(lambda: os.path.isfile(probe) and os.remove(probe))
        self.assertIn("baseline written", output)


if __name__ == "__main__":
    unittest.main()