"""
Camada de aplicação — PriceSimulationService.

Responsável por orquestrar a criação de simulações de preço:
1. Buscar dados do banco (Product, Printer, SalesChannel, etc.)
2. Montar PricingInput
3. Executar PricingEngine.calculate()
4. Persistir PriceSimulation + PriceSimulationItems
5. Retornar PriceSimulation criada

Toda lógica matemática está na Engine (services.py).
Se a Engine lançar erro, o transaction.atomic() garante rollback.
"""

from decimal import Decimal

from django.db import transaction

from core.models import SystemConfig
from marketplace.models import SalesChannel
from pricing.models import PriceSimulation, PriceSimulationItem
from pricing.services import PricingEngine, PricingInput
from production.models import Printer, Product, ProductMaterial


class PriceSimulationService:
    """
    Serviço de aplicação para criação de simulações de preço.

    Nenhuma lógica matemática aqui — apenas orquestração.
    Toda matemática fica em PricingEngine (services.py).
    """

    @staticmethod
    def create_simulation(
        product_id: int,
        printer_id: int,
        channel_id: int,
        quantity: int,
        markup: Decimal | None,
        target_margin_percent: Decimal | None,
        extra_cost: Decimal = Decimal("0.00"),
        user=None,
    ) -> PriceSimulation:
        """
        Cria uma simulação de preço completa (imutável após criação).

        Args:
            product_id: ID do produto.
            printer_id: ID da impressora.
            channel_id: ID do canal de venda.
            quantity: Quantidade de peças.
            markup: Multiplicador de markup (modo DIRECT).
            target_margin_percent: Margem alvo (modo MARKETPLACE).
            extra_cost: Custo extra opcional.
            user: Usuário que está criando a simulação (opcional).

        Returns:
            PriceSimulation persistida com todos os itens.

        Raises:
            PricingError: Se a Engine detectar dados inválidos.
            Product.DoesNotExist: Se o produto não existir.
            Printer.DoesNotExist: Se a impressora não existir.
            SalesChannel.DoesNotExist: Se o canal não existir.
        """
        with transaction.atomic():
            # 1. Buscar entidades do banco
            product = Product.objects.get(pk=product_id)
            printer = Printer.objects.get(pk=printer_id)
            channel = SalesChannel.objects.get(pk=channel_id)
            config = SystemConfig.objects.get_or_create_singleton()

            # 2. Buscar materiais do produto
            product_materials = ProductMaterial.objects.filter(
                product=product
            ).select_related("material")

            materials_list = []
            for pm in product_materials:
                materials_list.append({
                    "material_id": pm.material_id,
                    "material_name": pm.material.name,
                    "weight_g": pm.quantity,
                    "cost_per_kg": pm.material.average_cost_per_unit,
                })

            # 3. Montar PricingInput
            pricing_input = PricingInput(
                product_id=product.pk,
                printer_id=printer.pk,
                channel_id=channel.pk,
                quantity=quantity,
                estimated_print_time_hours=product.estimated_print_time_hours,
                materials=[
                    {
                        "weight_g": m["weight_g"],
                        "cost_per_kg": m["cost_per_kg"],
                    }
                    for m in materials_list
                ],
                power_watts=printer.power_watts,
                acquisition_cost=printer.acquisition_cost,
                useful_life_hours=printer.useful_life_hours,
                commission_percent=channel.fee_percent,
                fixed_fee=channel.fixed_fee,
                tax_percent=channel.tax_percent,
                average_shipping_cost=channel.average_shipping_cost,
                kwh_cost=config.kwh_cost,
                failure_rate_percent=config.failure_rate_percent,
                extra_cost=extra_cost,
                markup=markup,
                target_margin_percent=target_margin_percent,
                pricing_mode=channel.pricing_mode,
            )

            # 4. Executar Engine (pura — se lançar erro, atomic faz rollback)
            result = PricingEngine.calculate(pricing_input)

            # 5. Persistir PriceSimulation com snapshot completo
            simulation = PriceSimulation(
                name=f"Sim — {product.name} × {quantity}",
                product=product,
                printer=printer,
                channel=channel,
                quantity=quantity,
                created_by=user,
                # Componentes de custo
                total_material_cost=result.material_cost,
                energy_cost=result.energy_cost,
                depreciation_cost=result.depreciation_cost,
                extra_cost=result.extra_cost,
                # Custos agregados
                unit_cost=result.unit_cost,
                total_cost=result.total_cost,
                # Preços
                suggested_price=result.suggested_price,
                minimum_price=result.minimum_price,
                # Lucro
                expected_profit_unit=result.expected_profit_unit,
                expected_profit_total=result.expected_profit_total,
                expected_margin_percent=result.expected_margin_percent,
                # Eficiência
                profit_per_hour=result.profit_per_hour,
            )
            simulation.save()

            # 6. Criar PriceSimulationItems — dados vindos da Engine (com falha aplicada)
            for i, mat_detail in enumerate(result.material_details):
                PriceSimulationItem.objects.create(
                    simulation=simulation,
                    material_id=materials_list[i]["material_id"],
                    quantity=mat_detail["weight_g"],
                    unit_cost=mat_detail["cost_per_kg"],
                    total=mat_detail["total"],
                )

            return simulation
