"""
Admin: marketplace
Registros: SalesChannel, Supplier, SupplierMaterial
"""

from django.contrib import admin

from .models import SalesChannel, Supplier, SupplierMaterial


@admin.register(SalesChannel)
class SalesChannelAdmin(admin.ModelAdmin):
    list_display = ["name", "fee_percent", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    readonly_fields = ["created_at", "updated_at"]


class SupplierMaterialInline(admin.TabularInline):
    model = SupplierMaterial
    extra = 1


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ["name", "contact_email", "phone", "created_at"]
    search_fields = ["name", "contact_email"]
    readonly_fields = ["created_at", "updated_at"]
    inlines = [SupplierMaterialInline]


@admin.register(SupplierMaterial)
class SupplierMaterialAdmin(admin.ModelAdmin):
    list_display = ["supplier", "material", "unit_price", "is_preferred"]
    list_filter = ["is_preferred", "supplier"]
    search_fields = ["supplier__name", "material__name"]
    readonly_fields = ["created_at", "updated_at"]
