from django import forms
from django.forms import inlineformset_factory
from marketplace.models import Supplier
from .models import Material, MaterialPurchase, Printer, Product, ProductMaterial


class MaterialPurchaseForm(forms.ModelForm):
    class Meta:
        model = MaterialPurchase
        fields = [
            'supplier', 'invoice_number', 'purchase_date',
            'total_quantity', 'total_cost', 'notes',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['supplier'].queryset = Supplier.objects.all().order_by('name')
        self.fields['supplier'].required = False
        self.fields['supplier'].empty_label = "— Sem fornecedor —"
        self.fields['supplier'].widget.attrs.update({'class': 'form-select'})

        self.fields['invoice_number'].required = False
        self.fields['invoice_number'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Ex: NF-2026-001',
        })

        self.fields['purchase_date'].widget = forms.DateInput(
            attrs={'class': 'form-control', 'type': 'date'},
            format='%Y-%m-%d',
        )
        self.fields['purchase_date'].input_formats = ['%Y-%m-%d']

        self.fields['total_quantity'].widget.attrs.update({
            'class': 'form-control text-end',
            'placeholder': '0',
            'step': '1',
            'min': '1',
        })

        self.fields['total_cost'].widget.attrs.update({
            'class': 'form-control text-end',
            'placeholder': '0.00',
            'step': '0.01',
            'min': '0',
        })

        self.fields['notes'].required = False
        self.fields['notes'].widget.attrs.update({
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Observações sobre esta compra (opcional)...',
        })

        for field_name, field in self.fields.items():
            if self.errors and field_name in self.errors:
                current = field.widget.attrs.get('class', '')
                if 'is-invalid' not in current:
                    field.widget.attrs['class'] = current + ' is-invalid'



class MaterialForm(forms.ModelForm):
    class Meta:
        model = Material
        fields = ['name', 'base_unit', 'is_active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['name'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Ex: Filamento PLA 1.75mm',
            'autofocus': True,
        })
        self.fields['base_unit'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Ex: g, ml, un',
        })
        self.fields['is_active'].widget.attrs.update({
            'class': 'form-check-input',
        })

        # Marca is-invalid em campos com erro
        for field_name, field in self.fields.items():
            if self.errors and field_name in self.errors:
                current = field.widget.attrs.get('class', '')
                if 'is-invalid' not in current:
                    field.widget.attrs['class'] = current + ' is-invalid'


class PrinterForm(forms.ModelForm):
    class Meta:
        model = Printer
        fields = ['name', 'power_watts', 'acquisition_cost', 'useful_life_hours', 'is_active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['name'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Ex: Bambu Lab X1 Carbon',
            'autofocus': True,
        })
        self.fields['power_watts'].widget.attrs.update({
            'class': 'form-control text-end',
            'placeholder': '0',
        })
        self.fields['acquisition_cost'].widget.attrs.update({
            'class': 'form-control text-end',
            'placeholder': '0,00',
        })
        self.fields['useful_life_hours'].widget.attrs.update({
            'class': 'form-control text-end',
            'placeholder': '0',
        })
        self.fields['is_active'].widget.attrs.update({
            'class': 'form-check-input',
        })

        # Marca is-invalid em campos com erro
        for field_name, field in self.fields.items():
            if self.errors and field_name in self.errors:
                current = field.widget.attrs.get('class', '')
                field.widget.attrs['class'] = current + ' is-invalid'


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ['name', 'sku', 'sale_price', 'estimated_print_time_hours', 'description', 'default_printer', 'is_active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['name'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Ex: Suporte Headset XYZ',
            'autofocus': True,
        })
        self.fields['default_printer'].widget.attrs.update({
            'class': 'form-select',
        })
        self.fields['sku'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Ex: HD-SUP-01',
        })
        self.fields['sale_price'].widget.attrs.update({
            'class': 'form-control text-end',
            'placeholder': '0,00',
        })
        self.fields['estimated_print_time_hours'].widget.attrs.update({
            'class': 'form-control text-end',
            'placeholder': '0,00',
        })
        self.fields['default_printer'].widget.attrs.update({
            'class': 'form-select',
        })
        self.fields['sku'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Ex: SUP-HS-XYZ',
        })
        self.fields['sale_price'].widget.attrs.update({
            'class': 'form-control text-end form-control-lg fw-bold text-success',
            'placeholder': '0.00',
            'step': '0.01',
            'min': '0',
        })
        self.fields['estimated_print_time_hours'].widget.attrs.update({
            'class': 'form-control text-end',
            'placeholder': '0.00',
            'step': '0.01',
            'min': '0',
        })
        self.fields['description'].widget.attrs.update({
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Descrição ou observações adicionais...',
        })
        self.fields['description'].required = False
        
        if 'is_active' in self.fields:
            self.fields['is_active'].widget.attrs.update({
                'class': 'form-check-input',
            })


class ProductMaterialForm(forms.ModelForm):
    class Meta:
        model = ProductMaterial
        fields = ['material', 'quantity']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['material'].queryset = Material.objects.filter(is_active=True).order_by('name')
        self.fields['material'].empty_label = "Selecione..."
        self.fields['material'].widget.attrs.update({
            'class': 'form-select form-select-sm material-select',
        })

        self.fields['quantity'].widget.attrs.update({
            'class': 'form-control form-control-sm text-end qty-input',
            'placeholder': '0.00',
            'step': '0.001',
            'min': '0',
        })

    def clean_quantity(self):
        quantity = self.cleaned_data.get('quantity')
        if quantity is not None and quantity <= 0:
            raise forms.ValidationError("A quantidade deve ser maior que zero.")
        return quantity


class BaseProductMaterialFormSet(forms.models.BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return

        materials = set()
        total_valid = 0

        for form in self.forms:
            if self.can_delete and self._should_delete_form(form):
                continue

            if form.cleaned_data:
                material = form.cleaned_data.get('material')
                if material:
                    total_valid += 1
                    if material in materials:
                        raise forms.ValidationError(f"O material '{material.name}' já foi adicionado. Por favor, remova o item duplicado.")
                    materials.add(material)

        if total_valid == 0:
            raise forms.ValidationError("Um produto deve conter pelo menos 1 material na sua composição.")


# Inline formset para criar múltiplos materiais atrelados ao Produto de uma só vez
ProductMaterialFormSet = inlineformset_factory(
    Product,
    ProductMaterial,
    form=ProductMaterialForm,
    formset=BaseProductMaterialFormSet,
    extra=1,
    can_delete=True,
    min_num=1,
    validate_min=True,
)
