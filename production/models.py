"""
App: production
Models: Printer, Material, MaterialPurchase, Product, ProductMaterial, Order, OrderItem, ProductionLog
"""

from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import models, transaction
from django.db.models import functions as db_functions


class Printer(models.Model):
    """
    Impressora 3D cadastrada na fábrica.
    Usada para calcular custos de tempo e depreciação nas simulações de preço.
    """

    name = models.CharField(max_length=255, verbose_name="Nome")
    power_watts = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name="Potência (W)",
        help_text="Consumo elétrico da impressora em Watts.",
    )
    acquisition_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo de Aquisição (R$)",
        help_text="Valor total pago pela impressora.",
    )
    useful_life_hours = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Vida Útil (h)",
        help_text="Estimativa de horas totais de vida útil da impressora.",
    )
    is_active = models.BooleanField(default=True, verbose_name="Ativa")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Impressora"
        verbose_name_plural = "Impressoras"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["is_active"], name="printer_is_active_idx"),
        ]

    def __str__(self):
        return self.name


class Material(models.Model):
    """
    Material utilizado na produção (filamento, resina, etc.).

    Os campos `stock_quantity` e `average_cost_per_unit` são
    atualizados automaticamente a cada nova MaterialPurchase registrada,
    usando custo médio ponderado.
    """

    name = models.CharField(max_length=255, unique=True, verbose_name="Nome")
    base_unit = models.CharField(
        max_length=10,
        default="g",
        verbose_name="Unidade Base",
        help_text="Unidade base utilizada nos cálculos (ex: g, ml, un).",
    )
    stock_quantity = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        default=Decimal("0"),
        verbose_name="Saldo em Estoque",
        help_text="Quantidade atual disponível na unidade base.",
    )
    average_cost_per_unit = models.DecimalField(
        max_digits=14,
        decimal_places=6,
        default=Decimal("0"),
        verbose_name="Custo Médio por Unidade (R$)",
        help_text="Custo médio ponderado calculado automaticamente a cada compra.",
    )
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Material"
        verbose_name_plural = "Materiais"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.base_unit})"


class MaterialPurchase(models.Model):
    """
    Registro histórico de uma compra de material.

    Ao salvar, calcula automaticamente o custo por unidade base
    e atualiza Material.current_cost_per_unit.

    Imutável após criação (histórico de custos real).
    """

    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name="purchases",
        verbose_name="Material",
    )
    supplier = models.ForeignKey(
        "marketplace.Supplier",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="material_purchases",
        verbose_name="Fornecedor",
    )
    invoice_number = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        verbose_name="Número da Nota / Pedido",
    )
    total_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo Total (R$)",
        help_text="Valor total pago pela compra (sem frete ou outras despesas).",
    )
    total_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        verbose_name="Quantidade Total Comprada",
        help_text="Quantidade total na unidade base do material (ex: 1000 g).",
    )
    calculated_unit_cost = models.DecimalField(
        max_digits=12,
        decimal_places=6,
        editable=False,
        verbose_name="Custo por Unidade Calculado (R$)",
        help_text="Calculado automaticamente: total_cost / total_quantity.",
    )
    remaining_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        verbose_name="Quantidade Restante",
        help_text="Preparado para futuro controle de estoque. Inicializado com total_quantity.",
    )
    purchase_date = models.DateField(verbose_name="Data da Compra")
    notes = models.TextField(blank=True, verbose_name="Observações")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")

    class Meta:
        verbose_name = "Compra de Material"
        verbose_name_plural = "Compras de Material"
        ordering = ["-purchase_date", "-created_at"]
        indexes = [
            models.Index(fields=["material", "purchase_date"], name="matpurchase_mat_date_idx"),
        ]

    def __str__(self):
        return (
            f"{self.material.name} — {self.total_quantity}{self.material.base_unit} "
            f"em {self.purchase_date} (R${self.calculated_unit_cost}/{self.material.base_unit})"
        )

    def clean(self):
        """Validações de negócio antes de salvar."""
        if self.total_quantity is not None and self.total_quantity <= Decimal("0"):
            raise ValidationError(
                {"total_quantity": "A quantidade total deve ser maior que zero."}
            )
        if self.total_cost is not None and self.total_cost < Decimal("0"):
            raise ValidationError(
                {"total_cost": "O custo total não pode ser negativo."}
            )

    def save(self, *args, **kwargs):
        """
        Calcula custo médio ponderado e atualiza Material.

        Algoritmo:
            unit_cost = total_cost / total_quantity

            Se estoque_atual == 0:
                novo_custo_medio = unit_cost
            Senão:
                novo_custo_medio = (
                    (estoque_atual * custo_medio_atual)
                    + (total_quantity * unit_cost)
                ) / novo_estoque

        Regras:
            - total_quantity deve ser > 0 (validado em clean())
            - Usa Decimal exclusivamente, nunca float
            - transaction.atomic() + select_for_update() para consistência
        """
        self.full_clean()

        # Calcular custo por unidade desta compra
        self.calculated_unit_cost = (
            Decimal(str(self.total_cost)) / Decimal(str(self.total_quantity))
        ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

        # Inicializar remaining_quantity na criação
        if self.remaining_quantity is None:
            self.remaining_quantity = self.total_quantity

        with transaction.atomic():
            # Buscar material com lock para evitar race condition
            material = Material.objects.select_for_update().get(pk=self.material_id)

            estoque_atual = material.stock_quantity
            custo_medio_atual = material.average_cost_per_unit
            novo_estoque = estoque_atual + Decimal(str(self.total_quantity))

            if estoque_atual == Decimal("0"):
                novo_custo_medio = self.calculated_unit_cost
            else:
                novo_custo_medio = (
                    (estoque_atual * custo_medio_atual)
                    + (Decimal(str(self.total_quantity)) * self.calculated_unit_cost)
                ) / novo_estoque

            novo_custo_medio = novo_custo_medio.quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP
            )

            super().save(*args, **kwargs)

            Material.objects.filter(pk=self.material_id).update(
                stock_quantity=novo_estoque,
                average_cost_per_unit=novo_custo_medio,
                updated_at=db_functions.Now(),
            )


class Product(models.Model):
    """
    Produto fabricado. Contém tempo estimado de impressão como base padrão
    para simulações de preço.
    """

    name = models.CharField(max_length=255, verbose_name="Nome")
    description = models.TextField(blank=True, verbose_name="Descrição")
    sku = models.CharField(max_length=100, unique=True, verbose_name="SKU")
    default_printer = models.ForeignKey(
        "Printer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
        verbose_name="Impressora Padrão",
        help_text="Impressora recomendada/padrão para fabricar esta peça."
    )    
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    sale_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Preço de Venda (R$)",
    )
    estimated_print_time_hours = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name="Tempo Estimado de Impressão (h)",
        help_text=(
            "Base padrão de tempo de impressão para simulações de preço. "
            "Se não definido corretamente, toda simulação se torna manual."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Produto"
        verbose_name_plural = "Produtos"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["name"], name="product_name_idx"),
            models.Index(fields=["sku"], name="product_sku_idx"),
        ]

    def __str__(self):
        return f"{self.name} [{self.sku}]"

    @property
    def total_material_weight(self):
        """Peso total somado de todos os materiais usados."""
        return sum(item.quantity for item in self.materials.all())
    
    @property
    def estimated_material_cost(self):
        """
        Custo estimado de material: Σ(material.average_cost_per_unit × quantidade_BOM)
        """
        total = Decimal("0")
        for pm in self.materials.all():
            total += (pm.material.average_cost_per_unit * pm.quantity)
        return total.quantize(Decimal("0.001"))

    @property
    def estimated_machine_cost(self):
        """
        Custo estimado de máquina baseado na depreciação por hora da impressora padrão
        multiplicado pelo tempo de impressão estimado para essa peça.
        """
        if not self.default_printer or not self.default_printer.useful_life_hours:
            return Decimal("0.00")
            
        hourly_cost = (
            self.default_printer.acquisition_cost / self.default_printer.useful_life_hours
        )
        total = hourly_cost * self.estimated_print_time_hours
        return total.quantize(Decimal("0.001"))
        
    @property
    def estimated_base_cost(self):
        """Custo base da manufatura = Máquina + Matéria-Prima."""
        return self.estimated_material_cost + self.estimated_machine_cost
    
    @property
    def estimated_margin_percent(self):
        """
        Calcula a rentabilidade em percentual do markup atual.
        Formula: (price - cost) / price * 100
        """
        if not self.sale_price or self.sale_price == Decimal("0"):
            return Decimal("0.0")
            
        cost = self.estimated_base_cost
        margin = ((self.sale_price - cost) / self.sale_price) * Decimal("100")
        return margin.quantize(Decimal("0.1"))


class ProductMaterial(models.Model):
    """
    Composição de materiais de um produto.
    UniqueConstraint garante que um material não se repita no mesmo produto.
    """

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="materials",
        verbose_name="Produto",
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name="product_materials",
        verbose_name="Material",
    )
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=4,
        verbose_name="Quantidade",
    )

    class Meta:
        verbose_name = "Material do Produto"
        verbose_name_plural = "Materiais do Produto"
        constraints = [
            models.UniqueConstraint(
                fields=["product", "material"],
                name="unique_product_material",
            )
        ]

    def __str__(self):
        return f"{self.product.name} — {self.material.name} ({self.quantity} {self.material.base_unit})"


class Order(models.Model):
    """
    Ordem de produção materializada a partir de um Budget APPROVED.

    Regras:
        - Um Budget só pode gerar uma Order (unique=True).
        - Delete bloqueado se status != IN_PRODUCTION.
        - Transições controladas por métodos dedicados.

    Transições válidas:
        IN_PRODUCTION → FINISHED
        FINISHED → DELIVERED
        DELIVERED é estado final.
    """

    STATUS_IN_PRODUCTION = "IN_PRODUCTION"
    STATUS_FINISHED = "FINISHED"
    STATUS_DELIVERED = "DELIVERED"

    STATUS_CHOICES = [
        (STATUS_IN_PRODUCTION, "Em Produção"),
        (STATUS_FINISHED, "Finalizado"),
        (STATUS_DELIVERED, "Entregue"),
    ]

    VALID_TRANSITIONS = {
        STATUS_IN_PRODUCTION: {STATUS_FINISHED},
        STATUS_FINISHED: {STATUS_DELIVERED},
        STATUS_DELIVERED: set(),  # Estado final
    }

    budget = models.OneToOneField(
        "sales.Budget",
        on_delete=models.PROTECT,
        related_name="order",
        verbose_name="Orçamento",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_IN_PRODUCTION,
        verbose_name="Status",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="Criado por",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")

    class Meta:
        verbose_name = "Ordem de Produção"
        verbose_name_plural = "Ordens de Produção"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status"], name="order_status_idx"),
        ]

    def __str__(self):
        return f"Ordem #{self.pk} — Orçamento #{self.budget_id} — {self.get_status_display()}"

    def delete(self, *args, **kwargs):
        """Bloqueia exclusão se status não for IN_PRODUCTION."""
        if self.status != self.STATUS_IN_PRODUCTION:
            from django.core.exceptions import ValidationError
            raise ValidationError(
                f"Ordem #{self.pk} está em '{self.get_status_display()}' "
                f"e não pode ser excluída."
            )
        super().delete(*args, **kwargs)

    def _transition(self, new_status: str) -> None:
        """Realiza transição de status com validação."""
        from django.core.exceptions import ValidationError
        valid = self.VALID_TRANSITIONS.get(self.status, set())
        if new_status not in valid:
            raise ValidationError(
                f"Transição inválida: '{self.get_status_display()}' → '{new_status}'. "
                f"Transições permitidas: {valid or 'nenhuma (estado final)'}."
            )
        self.status = new_status
        self.save(update_fields=["status", "updated_at"])

    def finish(self) -> None:
        """IN_PRODUCTION → FINISHED"""
        self._transition(self.STATUS_FINISHED)

    def deliver(self) -> None:
        """FINISHED → DELIVERED"""
        self._transition(self.STATUS_DELIVERED)


class OrderItem(models.Model):
    """
    Item de uma ordem de produção.
    Referencia BudgetItem para rastreabilidade comercial → operacional.

    Sem valores financeiros — apenas estrutura operacional.
    """

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Ordem",
    )
    budget_item = models.ForeignKey(
        "sales.BudgetItem",
        on_delete=models.PROTECT,
        related_name="order_items",
        verbose_name="Item do Orçamento",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="order_items",
        verbose_name="Produto",
    )
    quantity = models.PositiveIntegerField(verbose_name="Quantidade")

    class Meta:
        verbose_name = "Item de Ordem"
        verbose_name_plural = "Itens de Ordem"
        ordering = ["id"]

    def __str__(self):
        return f"{self.product.name} x{self.quantity} (Ordem #{self.order_id})"


class ProductionLog(models.Model):
    """
    Log de produção real de uma peça/tentativa de impressão.

    Registra dados efetivos (tempo, falhas, material extra) que são a base
    para calcular o custo real de produção (production_total_cost_snapshot
    no SaleRecord).

    Cada Order pode ter múltiplos ProductionLogs — cada log representa
    uma tentativa de impressão (sucesso, falha ou reimpressão).
    """

    STATUS_SUCCESS = "SUCCESS"
    STATUS_FAILED = "FAILED"
    STATUS_REPRINT = "REPRINT"

    STATUS_CHOICES = [
        (STATUS_SUCCESS, "Sucesso"),
        (STATUS_FAILED, "Falhou"),
        (STATUS_REPRINT, "Reimpressão"),
    ]

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="production_logs",
        verbose_name="Ordem de Produção",
    )
    order_item = models.ForeignKey(
        OrderItem,
        on_delete=models.CASCADE,
        related_name="production_logs",
        verbose_name="Item da Ordem",
        help_text="Item específico que gerou esta tentativa de impressão.",
    )
    printer = models.ForeignKey(
        Printer,
        on_delete=models.PROTECT,
        related_name="production_logs",
        verbose_name="Impressora Usada",
        help_text="Impressora efetivamente usada nesta tentativa (pode diferir da planejada na Order).",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_SUCCESS,
        verbose_name="Status",
    )
    # Dados reais de tempo
    actual_print_time_hours = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name="Tempo Real de Impressão (h)",
        help_text="Tempo efetivo gasto nesta tentativa de impressão.",
    )
    started_at = models.DateTimeField(verbose_name="Início da Impressão")
    finished_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fim da Impressão",
    )
    # Material real consumido
    actual_material_used = models.DecimalField(
        max_digits=10,
        decimal_places=4,
        verbose_name="Material Real Consumido",
        help_text="Quantidade de material efetivamente gasto (inclui desperdício).",
    )
    estimated_material_consumption = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
        verbose_name="Consumo Estimado (BOM)",
        help_text="Consumo calculado automaticamente pela BOM antes da produção.",
    )
    actual_material_consumed = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
        verbose_name="Consumo Real de Material",
        help_text="Quantidade real consumida. Se não informada, usa o estimado da BOM.",
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name="production_logs",
        verbose_name="Material Principal",
    )
    extra_material_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        verbose_name="Custo Extra de Material (R$)",
        help_text="Custo de materiais extras não previstos (suportes, resina adicional, etc.).",
    )
    # Custo real calculado
    actual_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Custo Real Total (R$)",
        help_text=(
            "Custo real desta tentativa: "
            "material consumido + tempo de impressão × custo/hora + custo extra."
        ),
    )
    notes = models.TextField(
        blank=True,
        verbose_name="Observações",
        help_text="Descrição de falha, motivo de reimpressão, etc.",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")

    class Meta:
        verbose_name = "Log de Produção"
        verbose_name_plural = "Logs de Produção"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status"], name="productionlog_status_idx"),
        ]

    def __str__(self):
        return (
            f"Log #{self.pk} — Ordem #{self.order_id} — "
            f"{self.get_status_display()} — R$ {self.actual_cost}"
        )

    def save(self, *args, **kwargs):
        """
        Bloqueia a edição do log de produção pós-criação.
        Um log é o registro histórico definitivo da tentativa.
        """
        if self.pk:
            from django.core.exceptions import ValidationError
            raise ValidationError(
                f"Log de produção #{self.pk} não pode ser editado "
                f"após sua criação. Logs são históricos imutáveis."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Bloqueia exclusão se a ordem não estiver em produção."""
        if self.order.status != self.order.STATUS_IN_PRODUCTION:
            from django.core.exceptions import ValidationError
            raise ValidationError(
                f"Log de produção #{self.pk} não pode ser excluído "
                f"porque a ordem associada está em "
                f"'{self.order.get_status_display()}'."
            )
        super().delete(*args, **kwargs)

