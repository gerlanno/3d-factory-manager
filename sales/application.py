"""
Camada de aplicação — BudgetService.

Responsável por orquestrar a criação de orçamentos:
1. Buscar dados do banco (Customer, SalesChannel, PriceSimulations)
2. Validar consistência (canal, lista não vazia, sem duplicatas)
3. Gerar sequential_number seguro (select_for_update)
4. Criar Budget + BudgetItems com snapshots
5. Retornar Budget criado

Nenhuma lógica financeira aqui — apenas orquestração.
Todos os valores financeiros vêm de PriceSimulation já persistida.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from marketplace.models import SalesChannel
from pricing.models import PriceSimulation
from production.application import ProductionService
from production.models import Order
from sales.models import Budget, BudgetItem, Customer, SaleRecord


class BudgetService:
    """
    Serviço de aplicação para criação de orçamentos.

    Nenhuma lógica de cálculo aqui.
    Todos snapshots vêm direto de PriceSimulation.
    """

    @staticmethod
    def create_budget_from_simulations(
        client_id: int,
        channel_id: int,
        simulation_ids: list[int],
        user=None,
    ) -> Budget:
        """
        Cria um orçamento a partir de simulações de preço já persistidas.

        Args:
            client_id: ID do cliente.
            channel_id: ID do canal de venda.
            simulation_ids: Lista de IDs de PriceSimulation.
            user: Usuário que está criando o orçamento (opcional).

        Returns:
            Budget persistido com todos os itens.

        Raises:
            ValueError: Lista vazia, canal inconsistente ou simulações duplicadas.
            Customer.DoesNotExist: Cliente não encontrado.
            SalesChannel.DoesNotExist: Canal não encontrado.
            PriceSimulation.DoesNotExist: Simulação não encontrada.
        """

        # ── Validações pré-transação ──

        if not simulation_ids:
            raise ValueError("A lista de simulações não pode ser vazia.")

        # Verificar duplicatas
        if len(simulation_ids) != len(set(simulation_ids)):
            raise ValueError(
                "A lista de simulações contém IDs duplicados."
            )

        with transaction.atomic():
            # 1. Buscar entidades base
            client = Customer.objects.get(pk=client_id)
            channel = SalesChannel.objects.get(pk=channel_id)

            # 2. Buscar e validar simulações
            simulations_qs = (
                PriceSimulation.objects.filter(pk__in=simulation_ids)
                .select_related("product", "channel")
            )
            sim_by_id = {s.pk: s for s in simulations_qs}

            if len(sim_by_id) != len(simulation_ids):
                missing = set(simulation_ids) - set(sim_by_id.keys())
                raise ValueError(
                    f"Simulações não encontradas: {missing}"
                )

            # Preservar a ordem original dos IDs enviados pelo usuário
            simulations = [sim_by_id[sid] for sid in simulation_ids]

            # 3. Validar que todas pertencem ao mesmo canal
            for sim in simulations:
                if sim.channel_id != channel.pk:
                    raise ValueError(
                        f"Simulação #{sim.pk} pertence ao canal "
                        f"'{sim.channel.name}' (id={sim.channel_id}), "
                        f"mas o orçamento é do canal "
                        f"'{channel.name}' (id={channel.pk})."
                    )

            # 4. Gerar sequential_number seguro com lock
            last_budget = (
                Budget.objects
                .select_for_update()
                .order_by("-sequential_number")
                .values("sequential_number")
                .first()
            )
            next_number = (last_budget["sequential_number"] + 1) if last_budget else 1

            # 5. Criar Budget
            budget = Budget(
                sequential_number=next_number,
                client=client,
                channel=channel,
                status=Budget.STATUS_DRAFT,
                created_by=user,
            )
            budget.save()

            # 6. Criar BudgetItems com snapshots da simulação
            for sim in simulations:
                BudgetItem.objects.create(
                    budget=budget,
                    product=sim.product,
                    quantity=sim.quantity,
                    price_simulation=sim,
                    unit_price_snapshot=sim.suggested_price,
                    total_price_snapshot=sim.suggested_price * sim.quantity,
                    expected_profit_unit_snapshot=sim.expected_profit_unit,
                    expected_margin_percent_snapshot=sim.expected_margin_percent,
                )

            return budget


class SaleService:
    """
    Serviço de aplicação para fechamento financeiro definitivo de vendas.
    Consolida o custo real incorrido na produção e as taxas comerciais reais
    para cravar o lucro real definitivo do negócio.
    """

    @staticmethod
    def create_sale_record(
        order_id: int,
        actual_sale_price: Decimal,
        actual_fees: Decimal,
        sold_at,
        user=None,
    ) -> SaleRecord:
        """
        Registra uma venda concluída e calcula o lucro real definitivo.
        
        Args:
            order_id: ID da Order que foi DELIVERED.
            actual_sale_price: Preço final recebido do cliente.
            actual_fees: Taxas retidas pelo canal ou financeiras.
            sold_at: Data da venda formal.
            user: Usuário que registrou (se houver).
            
        Returns:
            SaleRecord imutável criado.
            
        Raises:
            ValidationError se regras financeiras/operacionais falharem.
        """
        with transaction.atomic():
            # 1. Buscar a Order com lock
            order = (
                Order.objects
                .select_for_update()
                .select_related("budget__channel")
                .get(pk=order_id)
            )

            # 2. Validações pré-condições
            if order.status != Order.STATUS_DELIVERED:
                raise ValidationError(
                    f"A ordem #{order.pk} está em '{order.get_status_display()}'. "
                    f"Apenas ordens entregues podem registrar venda."
                )

            if SaleRecord.objects.filter(order=order).exists():
                raise ValidationError(
                    f"A ordem #{order.pk} já possui uma venda registrada."
                )

            if actual_sale_price < Decimal("0"):
                raise ValidationError("O preço de venda não pode ser negativo.")

            if actual_fees < Decimal("0"):
                raise ValidationError("As taxas não podem ser negativas.")

            # 3. Buscar o Custo Real Agregado da Fábrica
            production_cost_snapshot = ProductionService.calculate_order_real_cost(order.pk)

            # Regra de maturidade: não vender sem ter custo registrado 
            # (evita lucro irreal)
            if production_cost_snapshot <= Decimal("0"):
                raise ValidationError(
                    f"A ordem #{order.pk} não possui custos de produção reais "
                    f"registrados. Não é possível fechar o lucro real."
                )

            # 4. Calcular o Lucro Real Definitivo
            actual_profit = actual_sale_price - actual_fees - production_cost_snapshot

            # 5. Quantização de segurança contra dízimas
            actual_sale_price = actual_sale_price.quantize(Decimal("0.01"))
            actual_fees = actual_fees.quantize(Decimal("0.01"))
            production_cost_snapshot = production_cost_snapshot.quantize(Decimal("0.01"))
            actual_profit = actual_profit.quantize(Decimal("0.01"))

            # 6. Salvar Registro Histórico Imutável
            sale_record = SaleRecord.objects.create(
                order=order,
                channel=order.budget.channel,
                sold_at=sold_at,
                actual_sale_price=actual_sale_price,
                actual_fees=actual_fees,
                production_total_cost_snapshot=production_cost_snapshot,
                actual_profit=actual_profit,
                created_by=user,
            )

            return sale_record
