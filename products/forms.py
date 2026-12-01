from django import forms
from .models import Product, ProductReview, Category


class ProductReviewForm(forms.ModelForm):
    class Meta:
        model = ProductReview
        fields = ['rating', 'title', 'review_text']
        widgets = {
            'rating': forms.RadioSelect(choices=[(i, f'{i}★') for i in range(1, 6)]),
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Summarize your review'
            }),
            'review_text': forms.Textarea(attrs={
                'class': 'form-control',
                'placeholder': 'Share your experience with this product',
                'rows': 4
            })
        }
        labels = {
            'rating': 'Your Rating',
            'title': 'Review Title',
            'review_text': 'Your Review'
        }


class ProductForm(forms.ModelForm):
    image1 = forms.FileField(
        widget=forms.ClearableFileInput(attrs={'accept': 'image/*'}),
        required=False,
        label="Product Image 1"
    )
    image2 = forms.FileField(
        widget=forms.ClearableFileInput(attrs={'accept': 'image/*'}),
        required=False,
        label="Product Image 2"
    )
    image3 = forms.FileField(
        widget=forms.ClearableFileInput(attrs={'accept': 'image/*'}),
        required=False,
        label="Product Image 3"
    )

    def __init__(self, *args, store=None, **kwargs):
        """Pass store= to confine the category choices to that shop.

        Categories are unique per shop, so the default `Category.objects.all()`
        would let a vendor attach ANOTHER shop's category to their product -
        a cross-tenant write through a perfectly ordinary form. Callers that
        pass a store get only their own categories; callers that pass none keep
        the platform-wide list for the legacy single-store admin.
        """
        super().__init__(*args, **kwargs)
        self.store = store
        if store is not None:
            self.fields['category'].queryset = Category.objects.filter(store=store)
            self.fields['category'].help_text = (
                'Categories belong to the platform. You can only pick from the '
                'categories available on Olid Stores.'
            )

    class Meta:
        model = Product
        fields = ['name', 'description', 'price', 'size', 'stock', 'reorder_level', 'category', 'image', 'is_editable']
        widgets = {
            'size': forms.Select(attrs={'class': 'form-select'}),
        }


class BulkProductForm(forms.Form):
    """Single product row used inside the bulk-add formset."""
    name = forms.CharField(
        max_length=200,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Product name'}),
    )
    description = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Description'}),
    )
    price = forms.DecimalField(
        max_digits=10, decimal_places=2, min_value=0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': '0.00', 'step': '0.01'}),
    )
    size = forms.ChoiceField(
        choices=Product.SIZE_CHOICES,
        initial=Product.SIZE_MEDIUM,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    stock = forms.IntegerField(
        min_value=0, initial=0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': '0'}),
    )
    reorder_level = forms.IntegerField(
        min_value=0, initial=5, required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': '5'}),
    )
    image = forms.ImageField(
        required=False,
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
    )
