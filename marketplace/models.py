"""
App: marketplace
Models: SalesChannel, Supplier, SupplierMaterial
"""

from django.db import models

from production.models import Material


class SalesChannel(models.Model):
    """
    Canal de venda (ex: Shopify, Mercado Livre, Loja Física).
    Possui taxa percentual cobrada sobre o valor de venda.
    """

    name = models.CharField(max_length=255, unique=True, verbose_name="Nome")
    pricing_mode = models.CharField(
        max_length=20,
        choices=[("DIRECT", "Markup Direto"), ("MARKETPLACE", "Marketplace Reverso")],
        default="DIRECT",
        verbose_name="Modo de Precificação",
        help_text="Define a estratégia de cálculo de preço para este canal.",
    )
    fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        verbose_name="Comissão (%)",
        help_text="Percentual de comissão cobrado pelo canal.",
    )
    tax_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        verbose_name="Imposto (%)",
        help_text="Percentual de imposto aplicável neste canal.",
    )
    fixed_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        verbose_name="Taxa Fixa (R$)",
        help_text="Taxa fixa por venda cobrada pelo canal.",
    )
    average_shipping_cost = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        verbose_name="Frete Médio (R$)",
        help_text="Custo médio de frete para este canal.",
    )
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Canal de Venda"
        verbose_name_plural = "Canais de Venda"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["name"], name="saleschannel_name_idx"),
            models.Index(fields=["is_active"], name="saleschannel_is_active_idx"),
        ]

    def __str__(self):
        return f"{self.name} ({self.fee_percent}%)"


class Supplier(models.Model):
    """
    Fornecedor de materiais.
    """

    name = models.CharField(max_length=255, verbose_name="Nome")
    contact_email = models.EmailField(blank=True, verbose_name="E-mail de Contato")
    phone = models.CharField(max_length=20, blank=True, verbose_name="Telefone")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Fornecedor"
        verbose_name_plural = "Fornecedores"
        ordering = ["name"]

    def __str__(self):
        return self.name


class SupplierMaterial(models.Model):
    """
    Preço de um material fornecido por um fornecedor específico.
    UniqueConstraint impede duplicatas de (fornecedor, material).
    """

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="materials",
        verbose_name="Fornecedor",
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name="supplier_materials",
        verbose_name="Material",
    )
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        verbose_name="Preço por Unidade (R$)",
    )
    is_preferred = models.BooleanField(
        default=False,
        verbose_name="Preferido",
        help_text="Indica se este é o fornecedor preferido para o material.",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Material do Fornecedor"
        verbose_name_plural = "Materiais do Fornecedor"
        ordering = ["supplier", "material"]
        constraints = [
            models.UniqueConstraint(
                fields=["supplier", "material"],
                name="unique_supplier_material",
            )
        ]

    def __str__(self):
        preferred = " ★" if self.is_preferred else ""
        return f"{self.supplier.name} → {self.material.name}{preferred}"
