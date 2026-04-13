"""
Admin: core
Registros: CustomUser, SystemConfig
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import CustomUser, SystemConfig


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    """Admin do usuário customizado, herda toda a funcionalidade do UserAdmin padrão."""

    fieldsets = UserAdmin.fieldsets + (
        ("Informações Adicionais", {"fields": ("phone",)}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Informações Adicionais", {"fields": ("phone",)}),
    )
    list_display = ["username", "email", "first_name", "last_name", "phone", "is_staff", "is_active"]
    search_fields = ["username", "email", "first_name", "last_name", "phone"]
    list_filter = ["is_staff", "is_active", "is_superuser"]


@admin.register(SystemConfig)
class SystemConfigAdmin(admin.ModelAdmin):
    """Admin do SystemConfig — exibe como singleton (apenas um registro permitido)."""

    list_display = ["company_name", "currency", "failure_rate_percent", "updated_at"]
    readonly_fields = ["created_at", "updated_at"]

    def has_add_permission(self, request):
        """Impede criação no admin se já existe um registro."""
        return not SystemConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        """Impede exclusão para preservar o singleton."""
        return False
