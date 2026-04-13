"""
Admin: pricing
Registros: PriceSimulation, PriceSimulationItem
"""

from django.contrib import admin

from .models import PriceSimulation, PriceSimulationItem


class PriceSimulationItemInline(admin.TabularInline):
    model = PriceSimulationItem
    extra = 0
    readonly_fields = ["material", "quantity", "unit_cost", "total"]

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PriceSimulation)
class PriceSimulationAdmin(admin.ModelAdmin):
    """
    PriceSimulation é imutável — campos cruciais são readonly.
    Não é permitido adicionar nem deletar via admin.
    """

    list_display = [
        "name", "product", "printer", "channel", "quantity",
        "suggested_price", "expected_margin_percent", "created_by", "created_at",
    ]
    list_filter = ["channel", "printer", "product"]
    search_fields = ["name", "product__name", "created_by__username"]
    readonly_fields = [
        "name", "product", "printer", "channel", "quantity",
        "created_by", "total_material_cost", "energy_cost", "depreciation_cost",
        "extra_cost", "unit_cost", "total_cost",
        "suggested_price", "minimum_price",
        "expected_profit_unit", "expected_profit_total",
        "expected_margin_percent", "profit_per_hour", "created_at",
    ]
    inlines = [PriceSimulationItemInline]

    def has_add_permission(self, request):
        """Simulações são criadas pela Service Layer, não manualmente."""
        return False

    def has_delete_permission(self, request, obj=None):
        """Simulações são imutáveis — não podem ser excluídas via admin."""
        return False

    def has_change_permission(self, request, obj=None):
        """Simulações são imutáveis — não podem ser editadas via admin."""
        return False


@admin.register(PriceSimulationItem)
class PriceSimulationItemAdmin(admin.ModelAdmin):
    list_display = ["simulation", "material", "quantity", "unit_cost", "total"]
    search_fields = ["simulation__name", "material__name"]
    readonly_fields = ["simulation", "material", "quantity", "unit_cost", "total"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False
