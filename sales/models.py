"""
App: sales
Models: Customer, Budget, BudgetItem, SaleRecord

Regras de integridade do Budget:
    - save() bloqueado se status != DRAFT
    - delete() bloqueado se status == APPROVED
    - Transições de status via métodos dedicados (approve, cancel, send)
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Customer(models.Model):
    """
    Cliente cadastrado no sistema.
    """

    name = models.CharField(max_length=255, verbose_name="Nome")
    email = models.EmailField(unique=True, verbose_name="E-mail")
    phone = models.CharField(max_length=20, blank=True, verbose_name="Telefone")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Cliente"
        verbose_name_plural = "Clientes"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Budget(models.Model):
    """
    Orçamento emitido para um cliente.

    Regras:
        - Apenas orçamentos em DRAFT podem ser editados.
        - Orçamentos APPROVED não podem ser excluídos.
        - Transições de status são controladas por métodos dedicados.

    Transições válidas:
        DRAFT → SENT, APPROVED, CANCELED
        SENT → APPROVED, CANCELED
        APPROVED e CANCELED são estados finais.
    """

    STATUS_DRAFT = "DRAFT"
    STATUS_SENT = "SENT"
    STATUS_APPROVED = "APPROVED"
    STATUS_CANCELED = "CANCELED"

    STATUS_CHOICES = [
        (STATUS_DRAFT, "Rascunho"),
        (STATUS_SENT, "Enviado"),
        (STATUS_APPROVED, "Aprovado"),
        (STATUS_CANCELED, "Cancelado"),
    ]

    # Transições permitidas: estado_atual → {estados_possíveis}
    VALID_TRANSITIONS = {
        STATUS_DRAFT: {STATUS_SENT, STATUS_APPROVED, STATUS_CANCELED},
        STATUS_SENT: {STATUS_APPROVED, STATUS_CANCELED},
        STATUS_APPROVED: set(),  # Estado final
        STATUS_CANCELED: set(),  # Estado final
    }

    sequential_number = models.PositiveIntegerField(
        verbose_name="Número Sequencial",
        help_text="Número único do orçamento. Gerado sequencialmente.",
    )
    client = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name="budgets",
        verbose_name="Cliente",
    )
    channel = models.ForeignKey(
        "marketplace.SalesChannel",
        on_delete=models.PROTECT,
        related_name="budgets",
        verbose_name="Canal de Venda",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="budgets",
        verbose_name="Criado por",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        verbose_name="Status",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Orçamento"
        verbose_name_plural = "Orçamentos"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status"], name="budget_status_idx"),
            models.Index(fields=["sequential_number"], name="budget_sequential_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["sequential_number"],
                name="unique_budget_sequential_number",
            )
        ]

    def __str__(self):
        return (
            f"Orçamento #{self.sequential_number} — "
            f"{self.client.name} ({self.get_status_display()})"
        )

    def save(self, *args, **kwargs):
        """
        Bloqueia edição se status não for DRAFT.
        Exceção: alterações de status via _transition() contornam com _force_save.
        """
        if self.pk:
            # Se já existe no banco e não é uma transição forçada
            if not getattr(self, "_force_save", False) and self.status != self.STATUS_DRAFT:
                raise ValidationError(
                    f"Orçamento #{self.sequential_number} está em "
                    f"'{self.get_status_display()}' e não pode ser editado."
                )
        super().save(*args, **kwargs)
        # Limpar flag após save
        self._force_save = False

    def delete(self, *args, **kwargs):
        """Bloqueia exclusão de orçamentos aprovados."""
        if self.status == self.STATUS_APPROVED:
            raise ValidationError(
                f"Orçamento #{self.sequential_number} foi aprovado "
                f"e não pode ser excluído."
            )
        super().delete(*args, **kwargs)

    def _transition(self, new_status: str) -> None:
        """
        Realiza transição de status com validação.
        Usa _force_save para contornar o bloqueio do save().
        """
        valid = self.VALID_TRANSITIONS.get(self.status, set())
        if new_status not in valid:
            raise ValidationError(
                f"Transição inválida: '{self.get_status_display()}' → '{new_status}'. "
                f"Transições permitidas: {valid or 'nenhuma (estado final)'}."
            )
        self.status = new_status
        self._force_save = True
        self.save(update_fields=["status", "updated_at"])

    def send(self) -> None:
        """DRAFT → SENT"""
        self._transition(self.STATUS_SENT)

    def approve(self) -> None:
        """DRAFT/SENT → APPROVED"""
        self._transition(self.STATUS_APPROVED)

    def cancel(self) -> None:
        """DRAFT/SENT → CANCELED"""
        self._transition(self.STATUS_CANCELED)


class BudgetItem(models.Model):
    """
    Item de um orçamento.

    Contém snapshots financeiros para garantir histórico auditável,
    independente de alterações futuras na simulação referenciada.
    """

    budget = models.ForeignKey(
        Budget,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Orçamento",
    )
    product = models.ForeignKey(
        "production.Product",
        on_delete=models.PROTECT,
        related_name="budget_items",
        verbose_name="Produto",
    )
    price_simulation = models.ForeignKey(
        "pricing.PriceSimulation",
        on_delete=models.PROTECT,
        related_name="budget_items",
        verbose_name="Simulação de Preço",
    )
    quantity = models.PositiveIntegerField(verbose_name="Quantidade")

    # Snapshots financeiros — imutáveis após criação
    unit_price_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Preço Unitário (snapshot R$)",
        help_text="Preço unitário no momento da criação do item.",
    )
    total_price_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Preço Total (snapshot R$)",
        help_text="Preço total no momento da criação do item.",
    )
    expected_profit_unit_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Lucro Unitário Esperado (snapshot R$)",
        help_text="Lucro unitário esperado no momento da criação do item.",
    )
    expected_margin_percent_snapshot = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        verbose_name="Margem Esperada (snapshot %)",
        help_text="Margem percentual esperada no momento da criação do item.",
    )

    class Meta:
        verbose_name = "Item do Orçamento"
        verbose_name_plural = "Itens do Orçamento"
        ordering = ["id"]

    def __str__(self):
        return f"{self.product.name} x{self.quantity} — R$ {self.total_price_snapshot}"


class SaleRecord(models.Model):
    """
    Registro financeiro definitivo de uma venda fechada.
    
    Criado após a finalização da Order, cravando o preço real da venda,
    as taxas cobradas e o snapshot do custo real incorrido para apurar
    o lucro real definitivo e não-calculável a posteriori.
    """

    order = models.OneToOneField(
        "production.Order",
        on_delete=models.PROTECT,
        related_name="sale_record",
        verbose_name="Ordem de Produção",
    )
    channel = models.ForeignKey(
        "marketplace.SalesChannel",
        on_delete=models.PROTECT,
        related_name="sale_records",
        verbose_name="Canal de Venda",
    )
    sold_at = models.DateTimeField(verbose_name="Vendido em")
    actual_sale_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Preço Real de Venda (R$)",
    )
    actual_fees = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Taxas Reais (R$)",
    )
    production_total_cost_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo Real de Produção (snapshot R$)",
        help_text=(
            "Custo real agregado das tentativas de impressão até o "
            "momento da venda. Não difere do agregado contábil real."
        ),
    )
    actual_profit = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Lucro Real (snapshot R$)",
        help_text=(
            "actual_sale_price - actual_fees - production_total_cost_snapshot. "
            "Snapshot final gravado permanentemente."
        ),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sale_records",
        verbose_name="Registrado por",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")

    class Meta:
        verbose_name = "Registro de Venda"
        verbose_name_plural = "Registros de Venda"
        ordering = ["-sold_at"]
        indexes = [
            models.Index(fields=["sold_at"], name="salerecord_sold_at_idx"),
            models.Index(fields=["channel"], name="salerecord_channel_idx"),
        ]

    def __str__(self):
        return (
            f"Venda #{self.pk} — Ordem #{self.order_id} "
            f"— R$ {self.actual_sale_price}"
        )

    def save(self, *args, **kwargs):
        """Bloqueia edição após a primeira persistência (Imutável)."""
        if self.pk:
            from django.core.exceptions import ValidationError
            raise ValidationError(
                f"Registro de venda #{self.pk} não pode ser editado. "
                "Fechamentos financeiros são contábeis e imutáveis."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Bloqueia exclusão permanentemente (Imutável)."""
        from django.core.exceptions import ValidationError
        raise ValidationError(
            f"Registro de venda #{self.pk} não pode ser excluído. "
            "Histórico financeiro deve ser mantido à auditoria."
        )
