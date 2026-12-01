from decimal import Decimal

from django import forms

from delivery.models import (
    DeliveryLocation,
    DeliveryPricingSettings,
    DeliverySizeRule,
    DeliveryZone,
    MajorCity,
)


class DeliveryPricingSettingsForm(forms.ModelForm):
    class Meta:
        model = DeliveryPricingSettings
        fields = ['base_price', 'rounding_step']
        widgets = {
            'base_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '50', 'min': '0'}),
            'rounding_step': forms.NumberInput(attrs={'class': 'form-control', 'step': '10', 'min': '1'}),
        }
        labels = {
            'base_price': 'Base delivery price (Small item, Zone 1 / Ekpan)',
            'rounding_step': 'Round final prices to nearest',
        }


class DeliverySizeRuleForm(forms.ModelForm):
    class Meta:
        model = DeliverySizeRule
        fields = ['size', 'multiplier']
        widgets = {
            'multiplier': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.1', 'min': '0.01'}),
        }


class DeliveryZoneForm(forms.ModelForm):
    class Meta:
        model = DeliveryZone
        fields = ['code', 'name', 'description', 'multiplier', 'is_available', 'sort_order']
        widgets = {
            'code': forms.TextInput(attrs={'class': 'form-control'}),
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.TextInput(attrs={'class': 'form-control'}),
            'multiplier': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.05', 'min': '0.01'}),
            'is_available': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'sort_order': forms.NumberInput(attrs={'class': 'form-control', 'min': '0'}),
        }


class DeliveryLocationForm(forms.ModelForm):
    class Meta:
        model = DeliveryLocation
        fields = ['state', 'lga', 'zone']
        widgets = {
            'state': forms.Select(attrs={'class': 'form-control'}),
            'lga': forms.Select(attrs={'class': 'form-control'}),
            'zone': forms.Select(attrs={'class': 'form-control'}),
        }


class MajorCityForm(forms.ModelForm):
    class Meta:
        model = MajorCity
        fields = ['state', 'city', 'kind', 'parent', 'lga', 'zone', 'is_active']
        widgets = {
            'state': forms.Select(attrs={'class': 'form-control'}),
            'city': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Warri'}),
            'kind': forms.Select(attrs={'class': 'form-control'}),
            'parent': forms.Select(attrs={'class': 'form-control'}),
            'lga': forms.Select(attrs={'class': 'form-control'}),
            'zone': forms.Select(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        labels = {
            'parent': 'Inside which city',
            'lga': 'LGA this place is in',
            'zone': 'Zone for this city',
        }
        help_texts = {
            'parent': 'Only for a district or area. Ekpan is a district of Warri, '
                      'so it nests under Warri rather than sitting beside it.',
            'lga': 'Links the place to its LGA so a customer cannot pair it with an '
                   'LGA it is not in. Leave blank if you are not sure.',
            'zone': 'Leave blank to use the LGA zone instead. Setting one prices this '
                    'city differently from the rest of its LGA.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only offer places and LGAs from the state this form is editing, and
        # never let a place be its own parent.
        instance = getattr(self, 'instance', None)
        state = None
        if instance is not None and instance.pk and instance.state:
            state = instance.state
            self.fields['parent'].queryset = MajorCity.objects.filter(
                state=state
            ).exclude(pk=instance.pk)
            self.fields['lga'].queryset = DeliveryLocation.objects.filter(
                state=state
            ).order_by('lga')
