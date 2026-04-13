from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView, UpdateView
from django.db import transaction
import json

from .forms import MaterialForm, MaterialPurchaseForm, PrinterForm, ProductForm, ProductMaterialFormSet
from .models import Material, MaterialPurchase, Printer, Product, ProductMaterial


# ─────────────────────────────────────────────────────────────
# Material
# ─────────────────────────────────────────────────────────────

class MaterialListView(ListView):
    model = Material
    template_name = 'production/material_list.html'
    context_object_name = 'materials'
    paginate_by = 10

    def get_queryset(self):
        queryset = super().get_queryset()
        q = self.request.GET.get('q')
        if q:
            queryset = queryset.filter(Q(name__icontains=q))
        return queryset


class MaterialCreateView(CreateView):
    model = Material
    form_class = MaterialForm
    template_name = 'production/material_form.html'
    success_url = reverse_lazy('production:material_list')

    def form_valid(self, form):
        messages.success(self.request, "Material cadastrado com sucesso!")
        return super().form_valid(form)


class MaterialUpdateView(UpdateView):
    model = Material
    form_class = MaterialForm
    template_name = 'production/material_form.html'
    success_url = reverse_lazy('production:material_list')

    def form_valid(self, form):
        messages.success(self.request, "Material atualizado com sucesso!")
        return super().form_valid(form)


class MaterialDeleteView(DeleteView):
    model = Material
    success_url = reverse_lazy('production:material_list')

    def form_valid(self, form):
        messages.success(self.request, "Material excluído com sucesso!")
        return super().form_valid(form)


# ─────────────────────────────────────────────────────────────
# Compras de Material (contextual)
# ─────────────────────────────────────────────────────────────

def material_purchases_list(request, material_id):
    """Histórico de compras de um material específico."""
    material = get_object_or_404(Material, pk=material_id)
    purchases = MaterialPurchase.objects.filter(
        material=material
    ).select_related('supplier').order_by('-purchase_date', '-created_at')

    # Identificar a compra mais recente
    latest_purchase_id = purchases.first().pk if purchases.exists() else None

    return render(request, 'production/material_purchase_list.html', {
        'material': material,
        'purchases': purchases,
        'latest_purchase_id': latest_purchase_id,
    })


def material_purchase_create(request, material_id):
    """Registra uma nova compra para um material."""
    material = get_object_or_404(Material, pk=material_id)

    preview_cost = None  # Custo calculado antes do POST para preview

    if request.method == 'POST':
        form = MaterialPurchaseForm(request.POST)
        if form.is_valid():
            purchase = form.save(commit=False)
            purchase.material = material
            try:
                purchase.save()
                messages.success(
                    request,
                    f"Compra registrada com sucesso! "
                    f"Custo por {material.base_unit} atualizado para "
                    f"R$ {purchase.calculated_unit_cost}."
                )
                return redirect('production:material_purchases_list', material_id=material.pk)
            except ValidationError as e:
                for field, errors in e.message_dict.items():
                    for error in errors:
                        form.add_error(field if field in form.fields else None, error)
    else:
        form = MaterialPurchaseForm()

    # Preview de cálculo: recalcular ao renderizar GET ou form inválido
    raw_qty = request.POST.get('total_quantity', '')
    raw_cost = request.POST.get('total_cost', '')
    try:
        qty = Decimal(raw_qty.replace(',', '.'))
        cost = Decimal(raw_cost.replace(',', '.'))
        if qty > 0 and cost >= 0:
            preview_cost = (cost / qty).quantize(Decimal('0.000001'))
    except Exception:
        pass

    return render(request, 'production/material_purchase_form.html', {
        'material': material,
        'form': form,
        'preview_cost': preview_cost,
    })


# ─────────────────────────────────────────────────────────────
# Printer
# ─────────────────────────────────────────────────────────────

class PrinterListView(ListView):
    model = Printer
    template_name = 'production/printer_list.html'
    context_object_name = 'printers'
    paginate_by = 10

    def get_queryset(self):
        queryset = super().get_queryset()
        q = self.request.GET.get('q')
        if q:
            queryset = queryset.filter(Q(name__icontains=q))
        return queryset


class PrinterCreateView(CreateView):
    model = Printer
    form_class = PrinterForm
    template_name = 'production/printer_form.html'
    success_url = reverse_lazy('production:printer_list')

    def form_valid(self, form):
        messages.success(self.request, "Impressora cadastrada com sucesso!")
        return super().form_valid(form)


class PrinterUpdateView(UpdateView):
    model = Printer
    form_class = PrinterForm
    template_name = 'production/printer_form.html'
    success_url = reverse_lazy('production:printer_list')

    def form_valid(self, form):
        messages.success(self.request, "Impressora atualizada com sucesso!")
        return super().form_valid(form)


class PrinterDeleteView(DeleteView):
    model = Printer
    success_url = reverse_lazy('production:printer_list')

    def form_valid(self, form):
        messages.success(self.request, "Impressora excluída com sucesso!")
        return super().form_valid(form)


# ─────────────────────────────────────────────────────────────
# Product & Bill of Materials (BOM)
# ─────────────────────────────────────────────────────────────

class ProductListView(ListView):
    model = Product
    template_name = 'production/product_list.html'
    context_object_name = 'products'
    paginate_by = 10

    def get_queryset(self):
        # Otimiza queries buscando os materiais e impressoras relacionados
        queryset = super().get_queryset().select_related(
            'default_printer'
        ).prefetch_related('materials__material')
        q = self.request.GET.get('q')
        if q:
            queryset = queryset.filter(Q(name__icontains=q) | Q(sku__icontains=q))
        return queryset


class ProductCreateView(CreateView):
    model = Product
    form_class = ProductForm
    template_name = 'production/product_form.html'
    success_url = reverse_lazy('production:product_list')

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        if self.request.POST:
            data['materials_formset'] = ProductMaterialFormSet(self.request.POST)
        else:
            data['materials_formset'] = ProductMaterialFormSet()
            
        data['materials_json'] = json.dumps({
            str(m.id): {
                'cost': float(m.average_cost_per_unit),
                'unit': m.base_unit
            } for m in Material.objects.filter(is_active=True)
        })
        data['printer_json'] = json.dumps({
            'hourly_depreciation': 0
        })
        return data

    def form_invalid(self, form):
        return super().form_invalid(form)

    def form_valid(self, form):
        context = self.get_context_data()
        materials_formset = context['materials_formset']

        # Salva em memória para popular FK no formset
        self.object = form.save(commit=False)
        materials_formset.instance = self.object

        if materials_formset.is_valid():
            with transaction.atomic():
                self.object.save()
                materials_formset.save()
            messages.success(self.request, "Produto e materiais salvos com sucesso!")
            return redirect(self.success_url)
        else:
            messages.error(self.request, "Verifique os erros na lista de materiais.")
            return self.form_invalid(form)


class ProductUpdateView(UpdateView):
    model = Product
    form_class = ProductForm
    template_name = 'production/product_form.html'
    success_url = reverse_lazy('production:product_list')

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        if self.request.POST:
            data['materials_formset'] = ProductMaterialFormSet(self.request.POST, instance=self.object)
        else:
            data['materials_formset'] = ProductMaterialFormSet(instance=self.object)
            
        data['materials_json'] = json.dumps({
            str(m.id): {
                'cost': float(m.average_cost_per_unit),
                'unit': m.base_unit
            } for m in Material.objects.filter(is_active=True)
        })
        # Informações da impressora padrão se houver para não puxar API, apenas para cálculo
        data['printer_json'] = json.dumps({
            'hourly_depreciation': float(self.object.default_printer.acquisition_cost / self.object.default_printer.useful_life_hours) if self.object.default_printer and self.object.default_printer.useful_life_hours else 0,
        })
        return data

    def form_valid(self, form):
        context = self.get_context_data()
        materials_formset = context['materials_formset']

        self.object = form.save(commit=False)
        materials_formset.instance = self.object

        if materials_formset.is_valid():
            with transaction.atomic():
                self.object.save()
                materials_formset.save()
            messages.success(self.request, "Produto atualizado com sucesso!")
            return redirect(self.success_url)
        else:
            messages.error(self.request, "Verifique os erros na lista de materiais.")
            return self.form_invalid(form)


class ProductDeleteView(DeleteView):
    model = Product
    success_url = reverse_lazy('production:product_list')

    def delete(self, request, *args, **kwargs):
        messages.success(request, "Produto excluído com sucesso!")
        return super().delete(request, *args, **kwargs)

