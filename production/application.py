"""
Camada de aplicação — OrderService + ProductionService.

OrderService:
    Responsável por orquestrar a conversão de Budget APPROVED em
    Order operacional.

ProductionService:
    Registra logs de produção, calcula custos reais e realiza a
    baixa de estoque automaticamente.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

from core.models import SystemConfig
from production.models import Material, Order, OrderItem, Printer, ProductionLog, ProductMaterial
from sales.models import Budget, BudgetItem


class OrderService:
    """
    Serviço de aplicação para conversão de orçamento em ordem de produção.

    Nenhum cálculo financeiro. Nenhuma dependência de PricingEngine.
    Apenas materializa a estrutura operacional.
    """

    @staticmethod
    def create_from_budget(
        budget_id: int,
        user=None,
    ) -> Order:
        """
        Converte um Budget APPROVED em Order operacional.

        Args:
            budget_id: ID do orçamento aprovado.
            user: Usuário que está criando a ordem (opcional).

        Returns:
            Order persistida com todos os itens.

        Raises:
            ValidationError: Budget não aprovado ou Order já existente.
            Budget.DoesNotExist: Orçamento não encontrado.
        """
        with transaction.atomic():
            # 1. Buscar Budget com lock para garantir consistência
            budget = (
                Budget.objects
                .select_for_update()
                .get(pk=budget_id)
            )

            # 2. Validar status
            if budget.status != Budget.STATUS_APPROVED:
                raise ValidationError(
                    f"Orçamento #{budget.sequential_number} está em "
                    f"'{budget.get_status_display()}'. "
                    f"Apenas orçamentos aprovados podem gerar ordens de produção."
                )

            # 3. Verificar se já existe Order vinculada
            if Order.objects.filter(budget=budget).exists():
                raise ValidationError(
                    f"Orçamento #{budget.sequential_number} já possui "
                    f"uma ordem de produção vinculada."
                )

            # 4. Criar Order
            order = Order.objects.create(
                budget=budget,
                status=Order.STATUS_IN_PRODUCTION,
                created_by=user,
            )

            # 5. Criar OrderItems a partir dos BudgetItems
            budget_items = BudgetItem.objects.filter(
                budget=budget
            ).select_related("product")

            for bi in budget_items:
                OrderItem.objects.create(
                    order=order,
                    budget_item=bi,
                    product=bi.product,
                    quantity=bi.quantity,
                )

            return order


class ProductionService:
    """
    Serviço de aplicação para gerenciar logs de produção reais.

    Responsável por:
    - Calcular custos reais incorridos (energia, depreciação, material, extras)
    - Calcular consumo estimado via BOM
    - Realizar baixa de estoque do material consumido
    - Garantir atomicidade e rastreabilidade
    """

    @staticmethod
    def register_production_log(
        order_item_id: int,
        printer_id: int,
        material_id: int,
        actual_print_time_hours: Decimal,
        actual_material_used: Decimal,
        status: str,
        started_at,
        finished_at=None,
        extra_material_cost: Decimal = Decimal("0.00"),
        notes: str = "",
        actual_material_consumed: Decimal = None,
    ) -> ProductionLog:
        """
        Registra uma tentativa de produção real e calcula os custos exatos.

        Fluxo de baixa de estoque:
            1. Calcular consumo_estimado pela BOM (quantity × qtd_itens)
            2. Se actual_material_consumed informado: usar esse valor
               Senão: usar consumo_estimado
            3. Validar saldo >= consumo_final
            4. Subtrair estoque com select_for_update()
            5. Salvar log com estimated e actual registrados

        Args:
            order_item_id: ID do item da ordem de produção.
            printer_id: ID da impressora usada.
            material_id: ID do material principal consumido.
            actual_print_time_hours: Tempo real de impressão.
            actual_material_used: Quantidade física de material usada.
            status: SUCCESS, FAILED ou REPRINT.
            started_at: Data/hora de início.
            finished_at: Data/hora de fim (opcional).
            extra_material_cost: Custo extra de material (R$).
            notes: Observações livres.
            actual_material_consumed: Consumo real editado manualmente.
                Se None, usa consumo_estimado (BOM).

        Returns:
            ProductionLog persistido.

        Raises:
            ValidationError se regras de negócio falharem.
        """
        with transaction.atomic():
            # 1. Buscar entidades com lock para operações de estoque
            order_item = (
                OrderItem.objects
                .select_for_update()
                .select_related("order", "product")
                .get(pk=order_item_id)
            )
            material = Material.objects.select_for_update().get(pk=material_id)
            printer = Printer.objects.get(pk=printer_id)
            system_config = SystemConfig.objects.get_or_create_singleton()

            # 2. Validações de negócio
            if order_item.order.status != Order.STATUS_IN_PRODUCTION:
                raise ValidationError(
                    f"Apenas ordens em '{Order.STATUS_IN_PRODUCTION}' "
                    f"podem receber logs de produção. Status atual: "
                    f"'{order_item.order.get_status_display()}'."
                )

            if actual_print_time_hours <= Decimal("0"):
                raise ValidationError("Tempo de impressão real deve ser maior que 0.")

            if actual_material_used < Decimal("0"):
                raise ValidationError("Material consumido real não pode ser negativo.")

            valid_statuses = dict(ProductionLog.STATUS_CHOICES).keys()
            if status not in valid_statuses:
                raise ValidationError(f"Status inválido. Escolha entre: {list(valid_statuses)}")

            if printer.useful_life_hours <= Decimal("0"):
                raise ValidationError(
                    f"Impressora '{printer.name}' com vida útil inválida. "
                    f"O valor deve ser maior que 0."
                )

            if finished_at and finished_at < started_at:
                raise ValidationError("A data de término não pode ser anterior à data de início.")

            if not order_item.product.materials.filter(material_id=material_id).exists():
                raise ValidationError(
                    f"O material '{material.name}' não pertence à composição "
                    f"do produto '{order_item.product.name}'."
                )

            # 3. Calcular consumo estimado via BOM
            bom_entries = ProductMaterial.objects.filter(
                product=order_item.product,
                material_id=material_id,
            )
            consumo_estimado = sum(
                pm.quantity * Decimal(str(order_item.quantity))
                for pm in bom_entries
            )
            consumo_estimado = Decimal(str(consumo_estimado)).quantize(Decimal("0.001"))

            # 4. Definir consumo final (manual ou estimado)
            if actual_material_consumed is not None:
                if actual_material_consumed < Decimal("0"):
                    raise ValidationError("Consumo real de material não pode ser negativo.")
                consumo_final = Decimal(str(actual_material_consumed)).quantize(Decimal("0.001"))
            else:
                consumo_final = consumo_estimado
                actual_material_consumed = consumo_final

            # 5. Validar saldo em estoque
            if consumo_final > Decimal("0") and material.stock_quantity < consumo_final:
                raise ValidationError(
                    f"Estoque insuficiente para '{material.name}'. "
                    f"Saldo disponível: {material.stock_quantity} {material.base_unit}. "
                    f"Consumo necessário: {consumo_final} {material.base_unit}."
                )

            # 6. Baixa de estoque (ocorre para SUCCESS, FAILED e REPRINT)
            if consumo_final > Decimal("0"):
                novo_estoque = material.stock_quantity - consumo_final
                Material.objects.filter(pk=material_id).update(
                    stock_quantity=novo_estoque,
                )

            # 7. CÁLCULO AUTOMÁTICO DO CUSTO REAL

            # Energia real = consumo Kwh * custo KWh
            consumo_kwh = (printer.power_watts / Decimal("1000")) * actual_print_time_hours
            energia_real = (consumo_kwh * system_config.kwh_cost).quantize(Decimal("0.01"))

            # Depreciação real = (Custo / Vida Útil) * Horas Usadas
            depreciation_per_hour = printer.acquisition_cost / printer.useful_life_hours
            depreciation_real = (depreciation_per_hour * actual_print_time_hours).quantize(Decimal("0.01"))

            # Material real = qtde consumida * custo médio por unidade
            material_real = (actual_material_used * material.average_cost_per_unit).quantize(Decimal("0.01"))

            # Custo extra
            extra_material_cost = extra_material_cost.quantize(Decimal("0.01"))

            # Custo total = Energia + Depreciação + Material + Custos Extras
            total_real = (energia_real + depreciation_real + material_real + extra_material_cost).quantize(Decimal("0.01"))

            # 8. Criar e retornar o ProductionLog
            log = ProductionLog.objects.create(
                order=order_item.order,
                order_item=order_item,
                printer=printer,
                material=material,
                status=status,
                actual_print_time_hours=actual_print_time_hours,
                actual_material_used=actual_material_used,
                estimated_material_consumption=consumo_estimado,
                actual_material_consumed=actual_material_consumed,
                extra_material_cost=extra_material_cost,
                actual_cost=total_real,
                started_at=started_at,
                finished_at=finished_at,
                notes=notes,
            )

            return log

    @staticmethod
    def calculate_order_real_cost(order_id: int) -> Decimal:
        """
        Calcula a soma de todos os custos de ProductionLogs de uma Order.
        Usado para popular production_total_cost_snapshot no fechamento da venda.
        """
        result = ProductionLog.objects.filter(order_id=order_id).aggregate(
            total_cost=Sum("actual_cost")
        )
        total = result["total_cost"] or Decimal("0.00")
        return total.quantize(Decimal("0.01"))
