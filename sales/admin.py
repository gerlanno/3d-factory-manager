"""
Admin: sales
Registros: Customer, Budget, BudgetItem, SaleRecord
"""

from django.contrib import admin

from .models import Budget, BudgetItem, Customer, SaleRecord


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ["name", "email", "phone", "created_at"]
    search_fields = ["name", "email", "phone"]
    readonly_fields = ["created_at", "updated_at"]


class BudgetItemInline(admin.TabularInline):
    model = BudgetItem
    extra = 0
    readonly_fields = [
        "unit_price_snapshot", "total_price_snapshot",
        "expected_profit_unit_snapshot", "expected_margin_percent_snapshot",
    ]


@admin.register(Budget)
class BudgetAdmin(admin.ModelAdmin):
    list_display = ["sequential_number", "client", "channel", "status", "created_by", "created_at"]
    list_filter = ["status", "channel"]
    search_fields = ["sequential_number", "client__name", "created_by__username"]
    readonly_fields = ["sequential_number", "created_at", "updated_at"]
    inlines = [BudgetItemInline]


@admin.register(BudgetItem)
class BudgetItemAdmin(admin.ModelAdmin):
    list_display = [
        "budget", "product", "quantity",
        "unit_price_snapshot", "total_price_snapshot",
        "expected_profit_unit_snapshot", "expected_margin_percent_snapshot",
    ]
    search_fields = ["budget__sequential_number", "product__name"]
    readonly_fields = [
        "unit_price_snapshot", "total_price_snapshot",
        "expected_profit_unit_snapshot", "expected_margin_percent_snapshot",
    ]


@admin.register(SaleRecord)
class SaleRecordAdmin(admin.ModelAdmin):
    list_display = [
        "pk", "order", "channel", "sold_at",
        "actual_sale_price", "actual_fees",
        "production_total_cost_snapshot", "actual_profit",
    ]
    list_filter = ["channel"]
    search_fields = ["order__budget__sequential_number"]
    readonly_fields = [
        "actual_sale_price", "actual_fees",
        "production_total_cost_snapshot", "actual_profit",
        "sold_at", "created_at",
    ]
