from django.test import TestCase
from django.core.exceptions import ValidationError
from stores.models import Store, ShopShowcase
from products.models import Product, Category
from django.contrib.auth import get_user_model


class ShopShowcaseTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='u', password='p')
        self.shop_a = Store.objects.create(name="Shop A", slug="shop-a", status="active", owner=self.user)
        self.shop_b = Store.objects.create(name="Shop B", slug="shop-b", status="active", owner=self.user)
        self.cat = Category.objects.create(name="Cat", store=self.shop_a, slug="cat")
        self.cat_b = Category.objects.create(name="CatB", store=self.shop_b, slug="catb")
        self.pa = Product.objects.create(name="PA", store=self.shop_a, category=self.cat, price=10, stock=5)
        self.pb = Product.objects.create(name="PB", store=self.shop_b, category=self.cat_b, price=10, stock=5)

    def test_cross_store_rejected(self):
        with self.assertRaises(ValidationError):
            ShopShowcase(store=self.shop_a, product=self.pb, position=0).full_clean()

    def test_direct_create_cross_store_fails(self):
        with self.assertRaises(ValidationError):
            ShopShowcase(store=self.shop_a, product=self.pb, position=0).save()

    def test_duplicate_rejected(self):
        ShopShowcase.objects.create(store=self.shop_a, product=self.pa, position=0)
        with self.assertRaises(Exception):
            ShopShowcase.objects.create(store=self.shop_a, product=self.pa, position=1)

    def test_max_ten_enforced(self):
        for i in range(10):
            p = Product.objects.create(name=f"P{i}", store=self.shop_a, category=self.cat, price=10, stock=5)
            ShopShowcase.objects.create(store=self.shop_a, product=p, position=i)
        extra = Product.objects.create(name="Extra", store=self.shop_a, category=self.cat, price=10, stock=5)
        with self.assertRaises(ValidationError):
            ShopShowcase(store=self.shop_a, product=extra, position=10).save()

    def test_cascade_delete(self):
        sc = ShopShowcase.objects.create(store=self.shop_a, product=self.pa, position=0)
        self.pa.delete()
        self.assertFalse(ShopShowcase.objects.filter(pk=sc.pk).exists())
