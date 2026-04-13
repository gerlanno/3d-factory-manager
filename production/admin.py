"""
Admin: production
Registros: Printer, Material, MaterialPurchase, Product, ProductMaterial, Order, OrderItem, ProductionLog
"""

from django.contrib import admin

from .models import (
    Material,
    MaterialPurchase,
    Order,
    OrderItem,
    Printer,
    Product,
    ProductionLog,
    ProductMaterial,
)


@admin.register(Printer)
class PrinterAdmin(admin.ModelAdmin):
    list_display = ["name", "power_watts", "acquisition_cost", "useful_life_hours", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    readonly_fields = ["created_at", "updated_at"]


class ProductMaterialInline(admin.TabularInline):
    model = ProductMaterial
    extra = 1
    autocomplete_fields = ["material"]


class MaterialPurchaseInline(admin.TabularInline):
    model = MaterialPurchase
    extra = 0
    readonly_fields = ["calculated_unit_cost", "remaining_quantity", "created_at"]
    fields = [
        "purchase_date", "supplier", "invoice_number",
        "total_quantity", "total_cost", "calculated_unit_cost",
        "remaining_quantity", "notes",
    ]

    def has_change_permission(self, request, obj=None):
        """Compras são imutáveis após criação."""
        return False


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = ["name", "base_unit", "stock_quantity", "average_cost_per_unit", "is_active", "updated_at"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    readonly_fields = ["stock_quantity", "average_cost_per_unit", "created_at", "updated_at"]
    inlines = [MaterialPurchaseInline]


@admin.register(MaterialPurchase)
class MaterialPurchaseAdmin(admin.ModelAdmin):
    list_display = [
        "material", "supplier", "purchase_date",
        "total_quantity", "total_cost", "calculated_unit_cost", "created_at",
    ]
    list_filter = ["material", "supplier", "purchase_date"]
    search_fields = ["material__name", "supplier__name", "invoice_number"]
    readonly_fields = ["calculated_unit_cost", "remaining_quantity", "created_at"]
    ordering = ["-purchase_date", "-created_at"]
    date_hierarchy = "purchase_date"

    def has_change_permission(self, request, obj=None):
        """Compras são históricas — imutáveis após criação."""
        return False


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ["name", "sku", "sale_price", "estimated_print_time_hours", "created_at"]
    search_fields = ["name", "sku"]
    readonly_fields = ["created_at", "updated_at"]
    inlines = [ProductMaterialInline]


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ["budget_item", "product", "quantity"]

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ProductionLogInline(admin.TabularInline):
    model = ProductionLog
    extra = 0
    readonly_fields = ["actual_cost", "created_at"]


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["pk", "budget", "status", "created_by", "created_at"]
    list_filter = ["status"]
    search_fields = ["budget__sequential_number"]
    readonly_fields = ["budget", "created_at", "updated_at"]
    inlines = [OrderItemInline, ProductionLogInline]


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ["order", "budget_item", "product", "quantity"]
    search_fields = ["order__pk", "product__name"]
    readonly_fields = ["order", "budget_item", "product", "quantity"]


@admin.register(ProductionLog)
class ProductionLogAdmin(admin.ModelAdmin):
    list_display = [
        "pk", "order", "printer", "status",
        "actual_print_time_hours", "actual_cost", "created_at",
    ]
    list_filter = ["status"]
    search_fields = ["order__pk"]
    readonly_fields = ["actual_cost", "created_at"]
