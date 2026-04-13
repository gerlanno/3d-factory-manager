from django.urls import path
from .views import (
    MaterialListView, MaterialCreateView,
    MaterialUpdateView, MaterialDeleteView,
    material_purchases_list, material_purchase_create,
    PrinterListView, PrinterCreateView,
    PrinterUpdateView, PrinterDeleteView,
    ProductListView, ProductCreateView,
    ProductUpdateView, ProductDeleteView,
)

app_name = 'production'

urlpatterns = [
    # Materiais
    path('materials/', MaterialListView.as_view(), name='material_list'),
    path('materials/new/', MaterialCreateView.as_view(), name='material_create'),
    path('materials/<int:pk>/edit/', MaterialUpdateView.as_view(), name='material_edit'),
    path('materials/<int:pk>/delete/', MaterialDeleteView.as_view(), name='material_delete'),

    # Compras de Material (contextual)
    path('materials/<int:material_id>/purchases/', material_purchases_list, name='material_purchases_list'),
    path('materials/<int:material_id>/purchases/new/', material_purchase_create, name='material_purchase_create'),

    # Impressoras
    path('printers/', PrinterListView.as_view(), name='printer_list'),
    path('printers/new/', PrinterCreateView.as_view(), name='printer_create'),
    path('printers/<int:pk>/edit/', PrinterUpdateView.as_view(), name='printer_edit'),
    path('printers/<int:pk>/delete/', PrinterDeleteView.as_view(), name='printer_delete'),

    # Produtos & BOM
    path('products/', ProductListView.as_view(), name='product_list'),
    path('products/new/', ProductCreateView.as_view(), name='product_create'),
    path('products/<int:pk>/edit/', ProductUpdateView.as_view(), name='product_edit'),
    path('products/<int:pk>/delete/', ProductDeleteView.as_view(), name='product_delete'),
]
