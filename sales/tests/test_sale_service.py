"""
Testes da camada de aplicação — SaleService.

Cobre a consolidação definitiva de lucro e venda baseada no
custo real acumulado por ProductionLogs operacionais.
"""

from decimal import Decimal
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from core.models import CustomUser, SystemConfig
from marketplace.models import SalesChannel
from pricing.application import PriceSimulationService
from production.application import OrderService, ProductionService
from production.models import Material, Order, Printer, Product, ProductMaterial, ProductionLog
from sales.application import BudgetService, SaleService
from sales.models import SaleRecord, Customer


class SaleServiceTestMixin:
    """Fixture com ciclo completo: Produto -> Simulação -> Orçamento -> Ordem -> Produção Real."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username="salestest", password="password"
        )

        self.printer = Printer.objects.create(
            name="Ender 3",
            power_watts=Decimal("200.00"),            # 0.2kW
            acquisition_cost=Decimal("5000.00"),
            useful_life_hours=Decimal("10000.00"),    # 0.50/h
            is_active=True,
        )

        self.material = Material.objects.create(
            name="PLA Red",
            base_unit="g",
            average_cost_per_unit=Decimal("0.10"),            # 100/kg
            stock_quantity=Decimal("10000.000"),              # estoque farto para os testes
        )

        self.product = Product.objects.create(
            name="Peça X",
            description="",
            sku="PX-01",
            sale_price=Decimal("100.00"),
            estimated_print_time_hours=Decimal("2.00"),
        )
        ProductMaterial.objects.create(
            product=self.product,
            material=self.material,
            quantity=Decimal("100.00"),
        )

        self.channel = SalesChannel.objects.create(
            name="Shopee",
            pricing_mode="DIRECT",
            fee_percent=Decimal("0.00"),
            tax_percent=Decimal("0.00"),
            fixed_fee=Decimal("0.00"),
            average_shipping_cost=Decimal("0.00"),
        )

        self.client = Customer.objects.create(
            name="Maria Venda",
            email="maria@venda.com",
        )

        config = SystemConfig.objects.get_or_create_singleton()
        SystemConfig.objects.filter(pk=config.pk).update(
            failure_rate_percent=Decimal("0.00"),
            kwh_cost=Decimal("1.00"),
        )

        # Ciclo
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            user=self.user,
        )
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[sim.pk],
            user=self.user,
        )
        budget.approve()

        self.order = OrderService.create_from_budget(budget_id=budget.pk)
        self.order_item = self.order.items.first()
        self.now = timezone.now()


class TestSaleService(SaleServiceTestMixin, TestCase):

    def _registrar_producao_e_entregar(self):
        """Helper para deixar a order apta para venda."""
        # Registra um custo de producao valido
        ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("1.00"),
            actual_material_used=Decimal("50.00"),
            status=ProductionLog.STATUS_SUCCESS,
            started_at=self.now,
        )
        # 0.20 (energia) + 0.50 (deprec) + 5.00 (material) = 5.70 custo real
        
        self.order.finish()
        self.order.deliver()

    def test_venda_valida(self):
        self._registrar_producao_e_entregar()

        sale = SaleService.create_sale_record(
            order_id=self.order.pk,
            actual_sale_price=Decimal("100.00"),
            actual_fees=Decimal("15.00"),
            sold_at=self.now,
            user=self.user,
        )

        self.assertIsNotNone(sale.pk)
        self.assertEqual(sale.order, self.order)
        self.assertEqual(sale.channel, self.order.budget.channel)
        
        # Custo = 5.70
        # Lucro = 100 - 15 - 5.70 = 79.30
        self.assertEqual(sale.production_total_cost_snapshot, Decimal("5.70"))
        self.assertEqual(sale.actual_profit, Decimal("79.30"))

    def test_venda_com_prejuizo(self):
        self._registrar_producao_e_entregar()

        sale = SaleService.create_sale_record(
            order_id=self.order.pk,
            actual_sale_price=Decimal("10.00"),
            actual_fees=Decimal("5.00"),
            sold_at=self.now,
        )

        # Lucro = 10.00 - 5.00 - 5.70 = -0.70
        self.assertEqual(sale.actual_profit, Decimal("-0.70"))

    def test_erro_se_order_nao_delivered(self):
        # Order ainda IN_PRODUCTION (não mudo status)

        with self.assertRaises(ValidationError) as ctx:
            SaleService.create_sale_record(
                order_id=self.order.pk,
                actual_sale_price=Decimal("100.00"),
                actual_fees=Decimal("10.00"),
                sold_at=self.now,
            )
        self.assertIn("Apenas ordens entregues", str(ctx.exception))

    def test_erro_se_custo_real_sem_logs_de_producao(self):
        # Avançar status sem registrar logs de produção
        self.order.finish()
        self.order.deliver()

        with self.assertRaises(ValidationError) as ctx:
            SaleService.create_sale_record(
                order_id=self.order.pk,
                actual_sale_price=Decimal("100.00"),
                actual_fees=Decimal("10.00"),
                sold_at=self.now,
            )
        self.assertIn("não possui custos de produção reais", str(ctx.exception))

    def test_erro_venda_duplicada(self):
        self._registrar_producao_e_entregar()

        # 1a venda OK
        SaleService.create_sale_record(
            order_id=self.order.pk,
            actual_sale_price=Decimal("100.00"),
            actual_fees=Decimal("10.00"),
            sold_at=self.now,
        )

        # 2a venda ERRO
        with self.assertRaises(ValidationError) as ctx:
            SaleService.create_sale_record(
                order_id=self.order.pk,
                actual_sale_price=Decimal("100.00"),
                actual_fees=Decimal("10.00"),
                sold_at=self.now,
            )
        self.assertIn("já possui uma venda registrada", str(ctx.exception))

    def test_rollback_e_precos_negativos(self):
        self._registrar_producao_e_entregar()

        with self.assertRaises(ValidationError):
            SaleService.create_sale_record(
                order_id=self.order.pk,
                actual_sale_price=Decimal("-10.00"),
                actual_fees=Decimal("0.00"),
                sold_at=self.now,
            )
        self.assertEqual(SaleRecord.objects.count(), 0)

        with self.assertRaises(ValidationError):
            SaleService.create_sale_record(
                order_id=self.order.pk,
                actual_sale_price=Decimal("10.00"),
                actual_fees=Decimal("-5.00"),
                sold_at=self.now,
            )
        self.assertEqual(SaleRecord.objects.count(), 0)

    def test_imutabilidade_bloqueio_de_edicao(self):
        self._registrar_producao_e_entregar()
        sale = SaleService.create_sale_record(
            order_id=self.order.pk,
            actual_sale_price=Decimal("100.00"),
            actual_fees=Decimal("10.00"),
            sold_at=self.now,
        )

        with self.assertRaises(ValidationError) as ctx:
            sale.actual_sale_price = Decimal("200.00")
            sale.save()
        self.assertIn("não pode ser editado", str(ctx.exception))

    def test_imutabilidade_bloqueio_de_delecao(self):
        self._registrar_producao_e_entregar()
        sale = SaleService.create_sale_record(
            order_id=self.order.pk,
            actual_sale_price=Decimal("100.00"),
            actual_fees=Decimal("10.00"),
            sold_at=self.now,
        )

        with self.assertRaises(ValidationError) as ctx:
            sale.delete()
        self.assertIn("não pode ser excluído", str(ctx.exception))
