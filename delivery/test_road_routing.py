from decimal import Decimal
from unittest.mock import Mock, patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from .distance import road_distance_between


@override_settings(
    DELIVERY_ROUTING_ENABLED=True,
    DELIVERY_ROUTING_URL='https://routing.example.test',
    DELIVERY_ROUTING_TIMEOUT=2.5,
    DELIVERY_ROUTING_CACHE_TTL=3600,
)
class RoadDistanceTests(SimpleTestCase):

    def setUp(self):
        cache.clear()

    @patch('delivery.distance.requests.get')
    def test_uses_driving_distance_and_caches_the_result(self, get):
        response = Mock()
        response.json.return_value = {'routes': [{'distance': 12345.6}]}
        get.return_value = response

        first = road_distance_between(5.01, 5.02, 5.11, 5.12)
        second = road_distance_between(5.01, 5.02, 5.11, 5.12)

        self.assertEqual(first, Decimal('12.3'))
        self.assertEqual(second, Decimal('12.3'))
        get.assert_called_once()
        self.assertIn('/route/v1/driving/5.02,5.01;5.12,5.11', get.call_args.args[0])

    @patch(
        'delivery.distance.requests.get',
        side_effect=requests.exceptions.Timeout('router unavailable'),
    )
    def test_router_failure_returns_none_for_the_haversine_fallback(self, get):
        self.assertIsNone(road_distance_between(5.01, 5.02, 5.11, 5.12))
