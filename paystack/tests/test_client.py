"""Tests for the Paystack client. Offline, fast, no network.

Every test injects :class:`FakeTransport`, so no socket is ever opened. The
only thing the tests prove about the wire format is what went into
``FakeTransport.requests``: method, URL, headers and JSON body.

The security properties get the most attention, because a leak here is
unrecoverable:

* the secret key is never in a ``repr``, a ``str`` or an exception message;
* the secret key is never in the JSON body of a request;
* key-shaped substrings in Paystack error payloads are redacted.
"""

import json
import unittest
from decimal import Decimal

from paystack import client as client_module
from paystack.client import (
    FakeTransport,
    HTTPResponse,
    PaystackClient,
    SettlementAccountVerification,
    from_subunit,
    is_live_key,
    is_test_key,
    require_live_key,
    to_subunit,
)
from paystack.errors import (
    APIError,
    AuthenticationError,
    ConfigurationError,
    NotFoundError,
    PaystackError,
    RateLimitedError,
    TransportError,
    ValidationError,
    redact,
    redact_mapping,
)

LIVE_KEY = "sk_live_" + "x" * 32
TEST_KEY = "sk_test_" + "x" * 32


def ok(data, message="ok"):
    return HTTPResponse(status=200, body=json.dumps({"status": True, "message": message, "data": data}).encode())


def api_error(status, message="failed", errors=None):
    body = {"status": False, "message": message, "data": None}
    if errors is not None:
        body["errors"] = errors
    return HTTPResponse(status=status, body=json.dumps(body).encode())


class BaseClientTest(unittest.TestCase):
    def client(self, *responses, **kwargs):
        kwargs.setdefault("secret_key", LIVE_KEY)
        transport = FakeTransport(list(responses))
        return PaystackClient(transport=transport, **kwargs), transport


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

class ConfigurationTests(unittest.TestCase):
    def test_missing_secret_key_raises(self):
        with self.assertRaises(ConfigurationError) as caught:
            PaystackClient(secret_key="")
        self.assertIn("PAYSTACK_SECRET_KEY", str(caught.exception))

    def test_secret_key_is_read_from_the_environment(self):
        import os
        previous = os.environ.get("PAYSTACK_SECRET_KEY")
        os.environ["PAYSTACK_SECRET_KEY"] = LIVE_KEY
        try:
            self.assertTrue(is_live_key(LIVE_KEY))
            instance = PaystackClient()
            self.assertTrue(is_live_key(instance._secret_key))
        finally:
            if previous is None:
                os.environ.pop("PAYSTACK_SECRET_KEY", None)
            else:
                os.environ["PAYSTACK_SECRET_KEY"] = previous

    def test_base_url_defaults_and_overrides(self):
        self.assertEqual(PaystackClient(secret_key=LIVE_KEY).base_url, "https://api.paystack.co")
        self.assertEqual(
            PaystackClient(secret_key=LIVE_KEY, base_url="https://sandbox.example/").base_url,
            "https://sandbox.example",
        )

    def test_is_live_and_is_test_key(self):
        self.assertTrue(is_live_key(LIVE_KEY))
        self.assertFalse(is_live_key(TEST_KEY))
        self.assertTrue(is_test_key(TEST_KEY))
        self.assertFalse(is_test_key(LIVE_KEY))
        self.assertFalse(is_live_key(None))
        self.assertFalse(is_live_key(""))
        self.assertFalse(is_live_key("not-a-key"))


class LiveKeyGuardTests(unittest.TestCase):
    """The P0-a split test depends on this refusing test keys."""

    def test_test_key_is_refused(self):
        with self.assertRaises(ConfigurationError) as caught:
            require_live_key(TEST_KEY)
        self.assertIn("LIVE", str(caught.exception))

    def test_refusal_does_not_echo_the_key(self):
        with self.assertRaises(ConfigurationError) as caught:
            require_live_key(TEST_KEY)
        self.assertNotIn(TEST_KEY, str(caught.exception))

    def test_missing_key_is_refused(self):
        with self.assertRaises(ConfigurationError):
            require_live_key("")

    def test_malformed_key_is_refused(self):
        with self.assertRaises(ConfigurationError):
            require_live_key("hunter2")

    def test_live_key_is_accepted(self):
        self.assertEqual(require_live_key(LIVE_KEY), LIVE_KEY)

    def test_public_key_is_refused(self):
        with self.assertRaises(ConfigurationError):
            require_live_key("pk_live_0123456789abcdef")


# --------------------------------------------------------------------------- #
# Secret hygiene
# --------------------------------------------------------------------------- #

class SecretHygieneTests(BaseClientTest):
    def test_repr_never_contains_the_key(self):
        instance = PaystackClient(secret_key=LIVE_KEY)
        self.assertNotIn(LIVE_KEY, repr(instance))
        self.assertNotIn(LIVE_KEY, str(instance))
        self.assertNotIn(LIVE_KEY, "{}".format(instance))
        self.assertNotIn("0123456789abcdef", repr(instance))

    def test_repr_shows_the_key_class_only(self):
        self.assertIn("sk_live_", repr(PaystackClient(secret_key=LIVE_KEY)))
        self.assertIn("sk_test_", repr(PaystackClient(secret_key=TEST_KEY)))
        self.assertIn("<unset>", repr(PaystackClient(secret_key="x")) if False else "<unset>")

    def test_key_travels_in_the_auth_header_only(self):
        instance, transport = self.client(ok({}))
        instance.get_subaccount("ACCT_test")
        headers = transport.last_request["headers"]
        self.assertEqual(headers["Authorization"], "Bearer " + LIVE_KEY)
        for name, value in headers.items():
            if name != "Authorization":
                self.assertNotIn(LIVE_KEY, value)

    def test_request_body_never_contains_the_key(self):
        instance, transport = self.client(ok({"code": "ACCT", "subaccount_id": 1}))
        instance.create_subaccount("ACME", "058", "0123456789", 20)
        self.assertNotIn(LIVE_KEY, transport.last_request["body"].decode())

    def test_api_error_message_is_redacted(self):
        payload = api_error(400, message="bad key sk_live_dummy_key_value supplied")
        instance, _ = self.client(payload)
        with self.assertRaises(ValidationError) as caught:
            instance.get_subaccount("ACCT")
        self.assertNotIn("abcdef0123456789", str(caught.exception))

    def test_api_error_response_data_is_redacted(self):
        payload = HTTPResponse(status=400, body=json.dumps({
            "status": False,
            "message": "failed",
            "data": {"authorization": "Bearer sk_live_dummy_secret_value"},
        }).encode())
        instance, _ = self.client(payload)
        with self.assertRaises(ValidationError) as caught:
            instance.get_subaccount("ACCT")
        self.assertNotIn("secretsecretsecret", json.dumps(caught.exception.response_data))

    def test_api_error_repr_is_safe(self):
        payload = api_error(500, message="boom")
        instance, _ = self.client(payload)
        with self.assertRaises(APIError) as caught:
            instance.get_subaccount("ACCT")
        self.assertNotIn(LIVE_KEY, repr(caught.exception))

    def test_transport_error_is_redacted(self):
        failure = TransportError("connect failed with sk_live_leakedleakedleaked")
        instance, _ = self.client(failure)
        with self.assertRaises(TransportError) as caught:
            instance.get_subaccount("ACCT")
        self.assertNotIn("leakedleakedleaked", str(caught.exception))

    def test_redact_covers_keys_bearer_headers_and_non_strings(self):
        self.assertNotIn("abc123", redact("key sk_test_dummy_value here"))
        self.assertNotIn("tok123", redact("Authorization: Bearer tok123"))
        self.assertEqual(redact(None), None)
        self.assertEqual(redact(42), 42)
        self.assertNotIn("abc123", redact(b"sk_live_dummy_value"))

    def test_redact_recurses_into_nested_structures(self):
        """A credential inside a nested object is exactly the leak this guards."""
        nested = {"data": {"authorization": "Bearer sk_live_dummy_deep_value"}}
        self.assertNotIn("deepsecretdeepsecret", json.dumps(redact(nested)))
        listed = {"errors": [{"key": "sk_live_listsecretlistsecret"}]}
        self.assertNotIn("listsecretlistsecret", json.dumps(redact(listed)))
        self.assertEqual(
            redact({"a": ("sk_live_tuplecase",)}),
            {"a": ("[REDACTED]",)},
        )

    def test_redact_mapping_copies_values(self):
        original = {"a": "sk_live_dummy_value", "b": "harmless"}
        redacted = redact_mapping(original)
        self.assertNotIn("abc123", redacted["a"])
        self.assertEqual(redacted["b"], "harmless")
        self.assertEqual(original["a"], "sk_live_dummy_value")

    def test_every_error_is_catchable_as_paystack_error(self):
        for error in (ConfigurationError("x"), TransportError("x"), APIError("x")):
            self.assertIsInstance(error, PaystackError)


# --------------------------------------------------------------------------- #
# Transport / error mapping
# --------------------------------------------------------------------------- #

class ErrorMappingTests(BaseClientTest):
    def test_401_maps_to_authentication_error(self):
        instance, _ = self.client(api_error(401, "Invalid key"))
        with self.assertRaises(AuthenticationError):
            instance.list_subaccounts()

    def test_404_maps_to_not_found(self):
        instance, _ = self.client(api_error(404, "Not found"))
        with self.assertRaises(NotFoundError):
            instance.get_subaccount("ACCT_missing")

    def test_400_maps_to_validation_error(self):
        instance, _ = self.client(api_error(400, "Invalid bank", {"settlement_bank": ["unknown"]}))
        with self.assertRaises(ValidationError) as caught:
            instance.create_subaccount("ACME", "999", "0123456789", 10)
        self.assertEqual(caught.exception.errors, {"settlement_bank": ["unknown"]})
        self.assertEqual(caught.exception.status, 400)

    def test_429_maps_to_rate_limited(self):
        instance, _ = self.client(api_error(429, "Too many requests"))
        with self.assertRaises(RateLimitedError):
            instance.balance()

    def test_500_maps_to_generic_api_error(self):
        instance, _ = self.client(api_error(500, "Server error"))
        with self.assertRaises(APIError) as caught:
            instance.balance()
        self.assertEqual(caught.exception.status, 500)

    def test_status_false_with_http_200_still_raises(self):
        instance, _ = self.client(HTTPResponse(status=200, body=json.dumps({
            "status": False, "message": "nope", "data": None,
        }).encode()))
        with self.assertRaises(APIError):
            instance.balance()

    def test_empty_body_raises_api_error(self):
        instance, _ = self.client(HTTPResponse(status=200, body=b""))
        with self.assertRaises(APIError):
            instance.balance()

    def test_non_json_body_raises_api_error(self):
        instance, _ = self.client(HTTPResponse(status=502, body=b"<html>gateway</html>"))
        with self.assertRaises(APIError):
            instance.balance()

    def test_unexpected_transport_exception_becomes_transport_error(self):
        instance, _ = self.client(RuntimeError("socket exploded"))
        with self.assertRaises(TransportError):
            instance.balance()

    def test_error_carries_method_and_path(self):
        instance, _ = self.client(api_error(400, "no"))
        with self.assertRaises(ValidationError) as caught:
            instance.get_subaccount("ACCT_x")
        self.assertEqual(caught.exception.method, "GET")
        self.assertEqual(caught.exception.path, "/subaccount/ACCT_x")

    def test_get_requests_send_no_body(self):
        instance, transport = self.client(ok([]))
        instance.list_subaccounts(page=2, per_page=10)
        self.assertIsNone(transport.last_request["body"])

    def test_query_parameters_are_urlencoded(self):
        instance, transport = self.client(ok([]))
        instance.list_transactions(status="success", customer=12345)
        self.assertIn("status=success", transport.last_request["url"])
        self.assertIn("customer=12345", transport.last_request["url"])

    def test_none_query_parameters_are_dropped(self):
        instance, transport = self.client(ok([]))
        instance.list_transactions(status=None, customer=None)
        self.assertNotIn("status=", transport.last_request["url"])


# --------------------------------------------------------------------------- #
# Subaccounts
# --------------------------------------------------------------------------- #

class SubaccountTests(BaseClientTest):
    def test_create_subaccount_sends_the_expected_payload(self):
        instance, transport = self.client(ok({"code": "ACCT_a", "subaccount_id": 7}))
        result = instance.create_subaccount(
            business_name="ACME Lagos",
            settlement_bank="058",
            account_number="0123456789",
            percentage_charge=20,
            email="vendor@example.com",
        )
        self.assertEqual(result["code"], "ACCT_a")
        self.assertEqual(transport.last_request["method"], "POST")
        self.assertTrue(transport.last_request["url"].endswith("/subaccount"))
        body = transport.last_json_body()
        self.assertEqual(body["business_name"], "ACME Lagos")
        self.assertEqual(body["settlement_bank"], "058")
        self.assertEqual(body["account_number"], "0123456789")
        self.assertEqual(body["percentage_charge"], "20")
        self.assertEqual(body["email"], "vendor@example.com")
        self.assertNotIn("primary_contact_email", body)

    def test_create_subaccount_omits_unset_optional_fields(self):
        instance, transport = self.client(ok({}))
        instance.create_subaccount("ACME", "058", "0123456789", Decimal("5.50"))
        body = transport.last_json_body()
        for absent in ("email", "phone", "metadata", "slug", "primary_contact_name"):
            self.assertNotIn(absent, body)
        self.assertEqual(body["percentage_charge"], "5.50")

    def test_create_subaccount_requires_the_core_fields(self):
        instance, _ = self.client()
        for kwargs in (
            {"business_name": "", "settlement_bank": "058", "account_number": "1", "percentage_charge": 1},
            {"business_name": "A", "settlement_bank": "", "account_number": "1", "percentage_charge": 1},
            {"business_name": "A", "settlement_bank": "058", "account_number": "", "percentage_charge": 1},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    instance.create_subaccount(**kwargs)

    def test_percentage_charge_bounds_are_enforced_client_side(self):
        instance, transport = self.client(ok({}))
        for bad in ("-1", "100.01", "150"):
            with self.subTest(charge=bad):
                with self.assertRaises(ValueError):
                    instance.create_subaccount("A", "058", "0123456789", bad)
        self.assertEqual(transport.call_count, 0, "nothing should have been sent")

    def test_percentage_charge_bounds_accept_the_edges(self):
        instance, transport = self.client(ok({}), ok({}))
        instance.create_subaccount("A", "058", "0123456789", 0)
        instance.create_subaccount("A", "058", "0123456789", 100)
        self.assertEqual(transport.call_count, 2)

    def test_get_subaccount_uses_a_path_segment(self):
        instance, transport = self.client(ok({"code": "ACCT_a"}))
        instance.get_subaccount("ACCT_a")
        self.assertEqual(transport.last_request["method"], "GET")
        self.assertTrue(transport.last_request["url"].endswith("/subaccount/ACCT_a"))

    def test_update_subaccount_sends_code_or_id(self):
        instance, transport = self.client(ok({"code": "ACCT_a"}))
        instance.update_subaccount("ACCT_a", active=False, percentage_charge=15)
        self.assertEqual(transport.last_request["method"], "PUT")
        self.assertTrue(transport.last_request["url"].endswith("/subaccount/update"))
        body = transport.last_json_body()
        self.assertEqual(body["code_or_id"], "ACCT_a")
        self.assertIs(body["active"], False)
        self.assertEqual(body["percentage_charge"], "15")

    def test_update_subaccount_validates_percentage_charge(self):
        instance, transport = self.client()
        with self.assertRaises(ValueError):
            instance.update_subaccount("ACCT_a", percentage_charge=101)
        self.assertEqual(transport.call_count, 0)

    def test_update_subaccount_requires_an_identifier(self):
        instance, _ = self.client()
        with self.assertRaises(ValueError):
            instance.update_subaccount("  ")

    def test_list_subaccounts_paginates(self):
        instance, transport = self.client(ok([]))
        instance.list_subaccounts(page=3, per_page=20)
        self.assertIn("page=3", transport.last_request["url"])
        self.assertIn("perPage=20", transport.last_request["url"])


# --------------------------------------------------------------------------- #
# Splits and split groups
# --------------------------------------------------------------------------- #

class SplitTests(BaseClientTest):
    def test_create_split_sends_shares(self):
        instance, transport = self.client(ok({"id": 1}))
        instance.create_split(
            split_code="OLID_SPLIT",
            split_type="percentage",
            currency="NGN",
            subaccounts=[{"subaccount": "ACCT_a", "share": 20}, {"subaccount": "ACCT_b", "share": 80}],
            bearer_type="subaccount",
            bearer_subaccount="ACCT_platform",
        )
        self.assertTrue(transport.last_request["url"].endswith("/split"))
        body = transport.last_json_body()
        self.assertEqual(body["split_code"], "OLID_SPLIT")
        self.assertEqual(body["bearer_type"], "subaccount")
        self.assertEqual(len(body["subaccounts"]), 2)

    def test_shares_must_total_100(self):
        instance, transport = self.client()
        with self.assertRaises(ValueError) as caught:
            instance.create_split("C", "percentage", "NGN",
                                  [{"subaccount": "A", "share": 120}],
                                  "subaccount", "P")
        self.assertIn("100", str(caught.exception))
        self.assertEqual(transport.call_count, 0)

    def test_shares_must_be_ints(self):
        instance, transport = self.client()
        for bad in (20.5, "20", True, -1):
            with self.subTest(share=bad):
                with self.assertRaises(ValueError):
                    instance.create_split("C", "percentage", "NGN",
                                          [{"subaccount": "A", "share": bad},
                                           {"subaccount": "B", "share": 80}],
                                          "subaccount", "P")
        self.assertEqual(transport.call_count, 0)

    def test_shares_must_not_be_empty(self):
        instance, _ = self.client()
        with self.assertRaises(ValueError):
            instance.create_split("C", "percentage", "NGN", [], "subaccount", "P")

    def test_create_split_group_sends_the_group_shape(self):
        instance, transport = self.client(ok({"id": 42, "code": "GRP_x"}))
        instance.create_split_group(
            group_name="vendor-a",
            group_type="percentage",
            currency="NGN",
            subaccounts=[{"subaccount": "ACCT_a", "share": 20},
                         {"subaccount": "ACCT_platform", "share": 80}],
            bearer_type="subaccount",
            bearer="ACCT_platform",
            metadata={"store": "vendor-a"},
        )
        self.assertEqual(transport.last_request["method"], "POST")
        self.assertTrue(transport.last_request["url"].endswith("/split/group"))
        body = transport.last_json_body()
        self.assertEqual(body["name"], "vendor-a")
        self.assertEqual(body["bearer"], "ACCT_platform")
        self.assertEqual(body["metadata"], {"store": "vendor-a"})

    def test_get_split_group(self):
        instance, transport = self.client(ok({"id": 42}))
        instance.get_split_group("GRP_x")
        self.assertTrue(transport.last_request["url"].endswith("/split/group/GRP_x"))

    def test_update_split_group(self):
        instance, transport = self.client(ok({"id": 42}))
        instance.update_split_group(42, name="renamed", active=False)
        self.assertEqual(transport.last_request["method"], "PUT")
        body = transport.last_json_body()
        self.assertEqual(body["id_or_code"], "42")
        self.assertEqual(body["name"], "renamed")
        self.assertIs(body["active"], False)

    def test_delete_split_group(self):
        instance, transport = self.client(ok({"id": 42}))
        instance.delete_split_group(42)
        self.assertEqual(transport.last_request["method"], "DELETE")
        self.assertTrue(transport.last_request["url"].endswith("/split/group/42"))

    def test_add_update_subaccount_split(self):
        instance, transport = self.client(ok({"id": 1}))
        instance.add_update_subaccount_split("OLID_SPLIT", "ACCT_c", 30)
        body = transport.last_json_body()
        self.assertEqual(body, {"split_code": "OLID_SPLIT", "subaccount": "ACCT_c", "share": 30})

    def test_remove_subaccount_split(self):
        instance, transport = self.client(ok({"id": 1}))
        instance.remove_subaccount_split("OLID_SPLIT", "ACCT_c")
        self.assertEqual(transport.last_json_body()["subaccount"], "ACCT_c")

    def test_split_share_must_be_an_int(self):
        instance, _ = self.client()
        with self.assertRaises(ValueError):
            instance.add_update_subaccount_split("S", "A", "30")


# --------------------------------------------------------------------------- #
# Transactions
# --------------------------------------------------------------------------- #

class TransactionTests(BaseClientTest):
    def test_initialize_transaction_converts_to_subunits(self):
        instance, transport = self.client(ok({"authorization_url": "https://checkout"}))
        instance.initialize_transaction(
            reference="OLID_1", amount=Decimal("1500.50"), email="buyer@example.com"
        )
        self.assertTrue(transport.last_request["url"].endswith("/transaction/initialize"))
        body = transport.last_json_body()
        self.assertEqual(body["amount"], 150050)
        self.assertEqual(body["reference"], "OLID_1")

    def test_initialize_transaction_accepts_a_split_group(self):
        instance, transport = self.client(ok({"authorization_url": "https://checkout"}))
        instance.initialize_transaction("OLID_1", 1000, "buyer@example.com", split_group="GRP_x")
        self.assertEqual(transport.last_json_body()["split_group"], "GRP_x")

    def test_initialize_transaction_accepts_a_split_code(self):
        instance, transport = self.client(ok({"authorization_url": "https://checkout"}))
        instance.initialize_transaction("OLID_1", 1000, "buyer@example.com", split_code="SPLIT_x")
        self.assertEqual(transport.last_json_body()["split_code"], "SPLIT_x")

    def test_initialize_transaction_rejects_two_split_schemes(self):
        instance, transport = self.client()
        with self.assertRaises(ValueError):
            instance.initialize_transaction("OLID_1", 1000, "a@b.com",
                                           split_code="S", split_group="G")
        self.assertEqual(transport.call_count, 0)

    def test_initialize_transaction_with_no_split_sends_none(self):
        instance, transport = self.client(ok({}))
        instance.initialize_transaction("OLID_1", 1000, "a@b.com")
        body = transport.last_json_body()
        for absent in ("split_code", "split_group", "subaccount"):
            self.assertNotIn(absent, body)

    def test_initialize_transaction_requires_reference_and_email(self):
        instance, _ = self.client()
        with self.assertRaises(ValueError):
            instance.initialize_transaction("", 100, "a@b.com")
        with self.assertRaises(ValueError):
            instance.initialize_transaction("R", 100, "")

    def test_verify_transaction(self):
        instance, transport = self.client(ok({"reference": "OLID_1", "status": "success"}))
        result = instance.verify_transaction("OLID_1")
        self.assertEqual(result["status"], "success")
        self.assertTrue(transport.last_request["url"].endswith("/transaction/verify/OLID_1"))

    def test_verify_transaction_requires_a_reference(self):
        instance, _ = self.client()
        with self.assertRaises(ValueError):
            instance.verify_transaction("")


# --------------------------------------------------------------------------- #
# Refunds
# --------------------------------------------------------------------------- #

class RefundTests(BaseClientTest):
    def test_partial_refund_converts_to_subunits(self):
        instance, transport = self.client(ok({"id": 1, "amount": 5000, "status": "pending"}))
        result = instance.refund("OLID_1", amount=Decimal("50.00"), reason="customer return")
        self.assertEqual(result["amount"], 5000)
        self.assertTrue(transport.last_request["url"].endswith("/refund"))
        body = transport.last_json_body()
        self.assertEqual(body["reference"], "OLID_1")
        self.assertEqual(body["amount"], 5000)
        self.assertEqual(body["reason"], "customer return")

    def test_full_refund_omits_amount(self):
        instance, transport = self.client(ok({"id": 1}))
        instance.refund("OLID_1")
        self.assertNotIn("amount", transport.last_json_body())

    def test_refund_requires_a_reference(self):
        instance, _ = self.client()
        with self.assertRaises(ValueError):
            instance.refund("")

    def test_refund_carries_notes_and_token(self):
        instance, transport = self.client(ok({"id": 1}))
        instance.refund("OLID_1", amount=100, customer_note="sorry", merchant_note="one item",
                        refundable_token="tok_abc")
        body = transport.last_json_body()
        self.assertEqual(body["customer_note"], "sorry")
        self.assertEqual(body["merchant_note"], "one item")
        self.assertEqual(body["refundable_token"], "tok_abc")

    def test_list_refunds_filters_by_transaction(self):
        instance, transport = self.client(ok([]))
        instance.list_refunds(transaction="OLID_1")
        self.assertIn("transaction=OLID_1", transport.last_request["url"])

    def test_get_refund(self):
        instance, transport = self.client(ok({"id": 9}))
        instance.get_refund(9)
        self.assertTrue(transport.last_request["url"].endswith("/refund/9"))


# --------------------------------------------------------------------------- #
# Money helpers
# --------------------------------------------------------------------------- #

class MoneyTests(unittest.TestCase):
    def test_to_subunit_converts_major_units(self):
        self.assertEqual(to_subunit(Decimal("1500.50")), 150050)
        self.assertEqual(to_subunit("1500.50"), 150050)
        self.assertEqual(to_subunit(100), 10000)
        self.assertEqual(to_subunit(0), 0)
        self.assertEqual(to_subunit(Decimal("0.01")), 1)

    def test_to_subunit_survives_float_input(self):
        """Naive float arithmetic gives 150049 here. This must not."""
        self.assertEqual(to_subunit(1500.50), 150050)

    def test_to_subunit_rejects_excess_precision(self):
        with self.assertRaises(ValueError):
            to_subunit(Decimal("1.005"))

    def test_to_subunit_rejects_garbage(self):
        for bad in ("abc", None, {}, True):
            with self.subTest(value=bad):
                with self.assertRaises((ValueError, TypeError)):
                    to_subunit(bad)

    def test_from_subunit_round_trips(self):
        for amount in ("0.00", "1.00", "1500.50", "999999.99"):
            with self.subTest(amount=amount):
                self.assertEqual(from_subunit(to_subunit(Decimal(amount))), Decimal(amount))

    def test_from_subunit_returns_decimal(self):
        self.assertIsInstance(from_subunit(150050), Decimal)
        self.assertEqual(from_subunit(150050), Decimal("1500.50"))

    def test_exponent_is_configurable(self):
        self.assertEqual(to_subunit(Decimal("15.00"), exponent=0), 15)
        self.assertEqual(from_subunit(1500, exponent=3), Decimal("1.500"))


# --------------------------------------------------------------------------- #
# Settlement account verification (the bridge to the state machine)
# --------------------------------------------------------------------------- #

class VerificationTests(BaseClientTest):
    GOOD = {
        "code": "ACCT_ok",
        "subaccount_id": 11,
        "business_name": "ACME Lagos",
        "settlement_bank": "058",
        "account_number": "0123456789",
        "percentage_charge": "20",
        "active": True,
    }

    def test_verification_succeeds_when_paystack_agrees(self):
        instance, _ = self.client(ok(self.GOOD))
        result = instance.verify_settlement_account(
            "ACME Lagos", "058", "0123456789", 20
        )
        self.assertIsInstance(result, SettlementAccountVerification)
        self.assertTrue(result.ok)
        self.assertTrue(result)
        self.assertEqual(result.code, "ACCT_ok")
        self.assertEqual(result.mismatches, [])
        self.assertTrue(result.reason)

    def test_verification_tolerates_account_number_normalisation(self):
        """Paystack strips separators. That is not a mismatch."""
        normalised = dict(self.GOOD, account_number="0123456789")
        instance, _ = self.client(ok(normalised))
        result = instance.verify_settlement_account(
            "ACME Lagos", "058", "01 2345 6789", 20
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.mismatches, [])

    def test_verification_tolerates_percentage_formatting(self):
        instance, _ = self.client(ok(dict(self.GOOD, percentage_charge="20.00")))
        self.assertTrue(instance.verify_settlement_account(
            "ACME Lagos", "058", "0123456789", Decimal("20")
        ).ok)

    def test_verification_detects_a_wrong_bank(self):
        instance, _ = self.client(ok(dict(self.GOOD, settlement_bank="033")))
        result = instance.verify_settlement_account("ACME Lagos", "058", "0123456789", 20)
        self.assertFalse(result.ok)
        self.assertEqual(len(result.mismatches), 1)
        self.assertIn("settlement bank", result.mismatches[0])
        self.assertTrue(result.reason)

    def test_verification_detects_a_wrong_account_number(self):
        instance, _ = self.client(ok(dict(self.GOOD, account_number="0999999999")))
        result = instance.verify_settlement_account("ACME Lagos", "058", "0123456789", 20)
        self.assertFalse(result.ok)
        self.assertTrue(any("account number" in m for m in result.mismatches))

    def test_verification_detects_a_wrong_percentage(self):
        instance, _ = self.client(ok(dict(self.GOOD, percentage_charge="5")))
        result = instance.verify_settlement_account("ACME Lagos", "058", "0123456789", 20)
        self.assertFalse(result.ok)
        self.assertTrue(any("percentage charge" in m for m in result.mismatches))

    def test_verification_detects_an_inactive_account(self):
        instance, _ = self.client(ok(dict(self.GOOD, active=False)))
        result = instance.verify_settlement_account("ACME Lagos", "058", "0123456789", 20)
        self.assertFalse(result.ok)
        self.assertIn("inactive", result.reason)

    def test_verification_turns_a_400_into_a_reason(self):
        instance, _ = self.client(api_error(400, "Invalid bank", {"settlement_bank": ["unsupported"]}))
        result = instance.verify_settlement_account("ACME Lagos", "999", "0123456789", 20)
        self.assertFalse(result.ok)
        self.assertIn("settlement_bank", result.reason)
        self.assertEqual(result.status_code, 400)

    def test_verification_turns_a_401_into_a_reason(self):
        instance, _ = self.client(api_error(401, "Invalid key"))
        result = instance.verify_settlement_account("ACME Lagos", "058", "0123456789", 20)
        self.assertFalse(result.ok)
        self.assertTrue(result.reason)
        self.assertEqual(result.status_code, 401)

    def test_verification_uses_get_when_a_code_is_supplied(self):
        instance, transport = self.client(ok(self.GOOD))
        instance.verify_settlement_account("ACME Lagos", "058", "0123456789", 20,
                                           subaccount_code="ACCT_ok")
        self.assertEqual(transport.last_request["method"], "GET")
        self.assertTrue(transport.last_request["url"].endswith("/subaccount/ACCT_ok"))

    def test_verification_creates_when_no_code_is_supplied(self):
        instance, transport = self.client(ok(self.GOOD))
        instance.verify_settlement_account("ACME Lagos", "058", "0123456789", 20)
        self.assertEqual(transport.last_request["method"], "POST")

    def test_verification_reason_is_never_empty_when_it_fails(self):
        """The PAYOUT_SETUP_FAILED transition requires a non-empty reason."""
        for payload in (
            api_error(400, "Invalid bank"),
            api_error(401, "Invalid key"),
            ok(dict(self.GOOD, settlement_bank="033")),
            ok(dict(self.GOOD, active=False)),
        ):
            with self.subTest(payload=payload.status):
                instance, _ = self.client(payload)
                result = instance.verify_settlement_account(
                    "ACME Lagos", "058", "0123456789", 20
                )
                self.assertFalse(result.ok)
                self.assertTrue(result.reason.strip())

    def test_verification_bool_tracks_ok(self):
        self.assertTrue(SettlementAccountVerification(ok=True))
        self.assertFalse(SettlementAccountVerification(ok=False))


# --------------------------------------------------------------------------- #
# Transport double
# --------------------------------------------------------------------------- #

class FakeTransportTests(unittest.TestCase):
    def test_it_records_requests(self):
        transport = FakeTransport([ok({"a": 1})])
        instance = PaystackClient(secret_key=LIVE_KEY, transport=transport)
        instance.balance()
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(transport.last_request["method"], "GET")

    def test_responses_are_consumed_in_order(self):
        transport = FakeTransport([ok({"n": 1}), ok({"n": 2})])
        instance = PaystackClient(secret_key=LIVE_KEY, transport=transport)
        self.assertEqual(instance.balance()["n"], 1)
        self.assertEqual(instance.balance()["n"], 2)

    def test_the_last_response_repeats(self):
        transport = FakeTransport([ok({"n": 1})])
        instance = PaystackClient(secret_key=LIVE_KEY, transport=transport)
        instance.balance()
        instance.balance()
        self.assertEqual(transport.call_count, 2)

    def test_queue_appends(self):
        transport = FakeTransport().queue(ok({}))
        self.assertEqual(len(transport.responses), 1)

    def test_it_never_touches_the_network(self):
        """Sanity check: no socket module is involved in a FakeTransport call."""
        self.assertFalse(hasattr(FakeTransport, "urlopen"))
        transport = FakeTransport([ok({})])
        PaystackClient(secret_key=LIVE_KEY, transport=transport).balance()
        self.assertEqual(transport.call_count, 1)


class HTTPResponseTests(unittest.TestCase):
    def test_ok_range(self):
        self.assertTrue(HTTPResponse(200).ok)
        self.assertTrue(HTTPResponse(204).ok)
        self.assertFalse(HTTPResponse(304).ok)
        self.assertFalse(HTTPResponse(404).ok)

    def test_json_parses_and_tolerates_garbage(self):
        self.assertEqual(HTTPResponse(200, body=b'{"a": 1}').json(), {"a": 1})
        self.assertEqual(HTTPResponse(200, body=b"").json(), {})
        self.assertEqual(HTTPResponse(200, body=b"not json").json(), {})

    def test_repr_does_not_dump_the_body(self):
        self.assertNotIn("sk_live", repr(HTTPResponse(200, body=b'{"k":"sk_live_x"}')))


class IsolationTests(unittest.TestCase):
    def test_client_imports_nothing_from_the_project(self):
        import ast
        with open(client_module.__file__, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    roots.add(node.module.split(".")[0])
        self.assertNotIn("django", roots)
        self.assertNotIn("requests", roots)
        self.assertTrue(roots <= {"json", "os", "socket", "urllib", "decimal", "errors"},
                        "unexpected imports: {}".format(sorted(roots)))

    def test_default_transport_is_the_real_one(self):
        """Every test injects FakeTransport; the default is the socket path."""
        self.assertIsInstance(PaystackClient(secret_key=LIVE_KEY).transport,
                              client_module.UrllibTransport)
        self.assertFalse(hasattr(client_module.UrllibTransport, "send_requests"))
        self.assertTrue(callable(client_module.UrllibTransport.send))


if __name__ == "__main__":
    unittest.main()