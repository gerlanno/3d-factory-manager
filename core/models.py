"""
App: core
Models: CustomUser, SystemConfig (singleton)
"""

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models


class CustomUser(AbstractUser):
    """
    Modelo de usuário customizado. Estende AbstractUser do Django.
    Sempre usar este model via AUTH_USER_MODEL = 'core.CustomUser'.
    """

    phone = models.CharField(
        max_length=20,
        blank=True,
        verbose_name="Telefone",
    )

    class Meta:
        verbose_name = "Usuário"
        verbose_name_plural = "Usuários"
        ordering = ["username"]

    def __str__(self):
        return self.get_full_name() or self.username


class SystemConfigManager(models.Manager):
    """Manager para garantir comportamento singleton do SystemConfig."""

    def get_or_create_singleton(self):
        """Retorna o único registro existente ou cria um novo."""
        obj = self.first()
        if obj is None:
            obj = self.create()
        return obj


class SystemConfig(models.Model):
    """
    Configuração global do sistema — padrão singleton.
    Apenas um registro deve existir; save() valida essa restrição.

    Nota: failure_rate_percent é utilizado APENAS em simulações de preço,
    não representa o custo real de produção.
    """

    company_name = models.CharField(
        max_length=255,
        default="Fábrica 3D",
        verbose_name="Nome da Empresa",
    )
    currency = models.CharField(
        max_length=10,
        default="BRL",
        verbose_name="Moeda",
    )
    failure_rate_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=5.00,
        verbose_name="Taxa de Falha (%)",
        help_text=(
            "Percentual de falha médio global. "
            "Usado APENAS no cálculo de simulações de preço, "
            "não representa custo real de produção."
        ),
    )
    kwh_cost = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=0.85,
        verbose_name="Custo do kWh (R$)",
        help_text="Custo por kilowatt-hora utilizado no cálculo de energia das simulações.",
    )
    monthly_operational_hours = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=720.00,
        verbose_name="Horas Operacionais Mensais",
        help_text="Usado como base 100% de capacidade nos relatórios de uso.",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    objects = SystemConfigManager()

    class Meta:
        verbose_name = "Configuração do Sistema"
        verbose_name_plural = "Configurações do Sistema"

    def __str__(self):
        return f"Config: {self.company_name}"

    def save(self, *args, **kwargs):
        """Impede criação de mais de um registro (singleton)."""
        if not self.pk and SystemConfig.objects.exists():
            raise ValidationError(
                "Apenas uma instância de SystemConfig é permitida. "
                "Edite o registro existente."
            )
        super().save(*args, **kwargs)
