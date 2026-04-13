"""
App: pricing
Models: PriceSimulation (imutável), PriceSimulationItem
"""

from django.conf import settings
from django.db import models


class ImmutableSimulationManager(models.Manager):
    """
    Manager que impede atualização de simulações existentes.
    PriceSimulation é um registro histórico — imutável após criação.
    """

    def update(self, **kwargs):
        raise NotImplementedError(
            "PriceSimulation é imutável. "
            "Não é possível atualizar simulações existentes. "
            "Crie uma nova simulação."
        )


class PriceSimulation(models.Model):
    """
    Snapshot completo de uma simulação de preço.
    IMUTÁVEL após criação — use ImmutableSimulationManager.

    Vincula produto, impressora e canal de venda para reconstituir
    o contexto real da simulação a qualquer momento.
    """

    name = models.CharField(max_length=255, verbose_name="Nome da Simulação")
    product = models.ForeignKey(
        "production.Product",
        on_delete=models.PROTECT,
        related_name="price_simulations",
        verbose_name="Produto",
    )
    printer = models.ForeignKey(
        "production.Printer",
        on_delete=models.PROTECT,
        related_name="price_simulations",
        verbose_name="Impressora",
        help_text="Impressora usada na simulação. Necessária para reconstituir o contexto.",
    )
    channel = models.ForeignKey(
        "marketplace.SalesChannel",
        on_delete=models.PROTECT,
        related_name="price_simulations",
        verbose_name="Canal de Venda",
    )
    quantity = models.PositiveIntegerField(
        default=1,
        verbose_name="Quantidade",
        help_text="Quantidade de peças simulada.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="price_simulations",
        verbose_name="Criado por",
    )
    # Valores calculados — snapshot completo da simulação
    # Componentes de custo
    total_material_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo Total de Material (R$)",
    )
    energy_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo de Energia (R$)",
    )
    depreciation_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo de Depreciação (R$)",
    )
    extra_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo Extra (R$)",
    )

    # Custos agregados
    unit_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo Unitário (R$)",
    )
    total_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo Total (R$)",
    )

    # Preços
    suggested_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Preço Sugerido (R$)",
    )
    minimum_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Preço Mínimo (R$)",
    )

    # Lucro
    expected_profit_unit = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Lucro Esperado Unitário (R$)",
    )
    expected_profit_total = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Lucro Esperado Total (R$)",
    )
    expected_margin_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        verbose_name="Margem Esperada (%)",
    )

    # Eficiência
    profit_per_hour = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Lucro por Hora (R$/h)",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")

    objects = ImmutableSimulationManager()

    class Meta:
        verbose_name = "Simulação de Preço"
        verbose_name_plural = "Simulações de Preço"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} — {self.product.name} @ R$ {self.suggested_price}"

    def save(self, *args, **kwargs):
        """Bloqueia alterações em simulações já salvas."""
        if self.pk:
            raise NotImplementedError(
                "PriceSimulation é imutável. "
                "Não é possível editar uma simulação existente."
            )
        super().save(*args, **kwargs)


class PriceSimulationItem(models.Model):
    """
    Detalhamento de material usado em uma simulação de preço.
    """

    simulation = models.ForeignKey(
        PriceSimulation,
        on_delete=models.PROTECT,
        related_name="items",
        verbose_name="Simulação",
    )
    material = models.ForeignKey(
        "production.Material",
        on_delete=models.PROTECT,
        related_name="simulation_items",
        verbose_name="Material",
    )
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=4,
        verbose_name="Quantidade",
    )
    unit_cost = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        verbose_name="Custo Unitário (R$)",
        help_text="Snapshot do custo unitário no momento da simulação.",
    )
    total = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        verbose_name="Total (R$)",
    )

    class Meta:
        verbose_name = "Item da Simulação"
        verbose_name_plural = "Itens da Simulação"
        ordering = ["material__name"]

    def __str__(self):
        return f"{self.material.name} x{self.quantity} = R$ {self.total}"
