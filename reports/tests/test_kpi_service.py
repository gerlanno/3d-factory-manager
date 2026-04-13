"""
Testes da camada de Analytics e KPIs — KPIService.

Valida as agregações não destrutivas (leitura pura) das entidades
ProductionLog, SaleRecord e SystemConfig.
"""

from decimal import Decimal
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from core.models import CustomUser, SystemConfig
from marketplace.models import SalesChannel
from pricing.application import PriceSimulationService
from production.application import OrderService, ProductionService
from production.models import Material, Order, Printer, Product, ProductMaterial, ProductionLog
from sales.application import BudgetService, SaleService
from reports.application import KPIService


class KPIServiceTestMixin:
    """Fixture gerando histórico de vendas consistentes para Analytics."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(username="analyst", password="password")

        # 10000h úteis
        self.printer = Printer.objects.create(
            name="KPIMaker",
            power_watts=Decimal("200.00"),
            acquisition_cost=Decimal("5000.00"),
            useful_life_hours=Decimal("10000.00"),
            is_active=True,
        )

        self.material = Material.objects.create(
            name="Analytics Material",
            base_unit="g",
            average_cost_per_unit=Decimal("0.10"),
            stock_quantity=Decimal("10000.000"),              # estoque farto para os testes
        )

        self.product = Product.objects.create(
            name="Product KPI",
            description="",
            sku="KPI-01",
            sale_price=Decimal("100.00"),
            estimated_print_time_hours=Decimal("2.00"),
        )
        ProductMaterial.objects.create(
            product=self.product,
            material=self.material,
            quantity=Decimal("100.00"),
        )

        self.channel1 = SalesChannel.objects.create(
            name="Retail Channel",
            pricing_mode="DIRECT",
            fee_percent=Decimal("0.00"),
            tax_percent=Decimal("0.00"),
            fixed_fee=Decimal("0.00"),
            average_shipping_cost=Decimal("0.00"),
        )

        # Sistema (base capacidade = 720h)
        config = SystemConfig.objects.get_or_create_singleton()
        SystemConfig.objects.filter(pk=config.pk).update(
            failure_rate_percent=Decimal("0.00"),
            kwh_cost=Decimal("1.00"),
            monthly_operational_hours=Decimal("720.00"),
        )

        self.client = CustomUser.objects.create_user(username="b2bclient", password="password")

        self.now = timezone.now()


class TestKPIService(KPIServiceTestMixin, TestCase):

    def _create_full_sale(self, print_time: str, mat_used: str, sale_price: str, fees: str, status: str = ProductionLog.STATUS_SUCCESS):
        """Helper para criar o ciclo final consolidado."""
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel1.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            user=self.user,
        )
        # O PriceSimulationService joga o cliente na Customer model, mas Budget usa client. pk 1
        from sales.models import Customer
        customer, _ = Customer.objects.get_or_create(name="KPI Cust", email=f"kpi{self.now.timestamp()}@kpi.com")

        budget = BudgetService.create_budget_from_simulations(
            client_id=customer.pk,
            channel_id=self.channel1.pk,
            simulation_ids=[sim.pk],
            user=self.user,
        )
        budget.approve()

        order = OrderService.create_from_budget(budget_id=budget.pk)
        oi = order.items.first()

        ProductionService.register_production_log(
            order_item_id=oi.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal(print_time),
            actual_material_used=Decimal(mat_used),
            status=status,
            started_at=self.now,
        )

        order.finish()
        order.deliver()

        if status == ProductionLog.STATUS_SUCCESS:
            sale = SaleService.create_sale_record(
                order_id=order.pk,
                actual_sale_price=Decimal(sale_price),
                actual_fees=Decimal(fees),
                sold_at=self.now,
            )
            return sale
        return None

    def test_get_total_profit(self):
        # Nenhuma venda
        self.assertEqual(KPIService.get_total_profit(), Decimal("0.00"))

        # Venda 1: Receita 100, Taxa 10
        # Custos: 
        # Energia = 0.20kW * 2h * 1BRL = 0.40
        # Deprec = 0.50/h * 2h = 1.00
        # Mat = 100g * 0.10 = 10.00
        # Total custo = 11.40
        # Lucro = 100 - 10 - 11.40 = 78.60
        self._create_full_sale("2.00", "100.00", "100.00", "10.00")
        
        # Venda 2: (mesmas props, muda venda): 200 - 0 - 11.40 = 188.60
        self._create_full_sale("2.00", "100.00", "200.00", "0.00")

        # Total Profit = 78.60 + 188.60 = 267.20
        self.assertEqual(KPIService.get_total_profit(), Decimal("267.20"))

    def test_get_profit_by_channel(self):
        self._create_full_sale("2.00", "100.00", "100.00", "10.00")
        
        channel_data = KPIService.get_profit_by_channel()
        self.assertEqual(len(channel_data), 1)
        self.assertEqual(channel_data[0]["channel_name"], "Retail Channel")
        self.assertEqual(channel_data[0]["total_profit"], Decimal("78.60"))
        self.assertEqual(channel_data[0]["total_revenue"], Decimal("100.00"))
        self.assertEqual(channel_data[0]["total_cost"], Decimal("11.40"))

    def test_get_profit_by_product(self):
        self._create_full_sale("2.00", "100.00", "100.00", "10.00")
        
        product_data = KPIService.get_profit_by_product()
        self.assertEqual(len(product_data), 1)
        self.assertEqual(product_data[0]["product_id"], self.product.pk)
        self.assertEqual(product_data[0]["total_profit"], Decimal("78.60"))
        self.assertEqual(product_data[0]["total_revenue"], Decimal("100.00"))

    def test_get_roi_by_printer(self):
        # 1 printer de aquisicao = 5000
        # Lucro atrelado = 78.60
        # ROI = 78.60 / 5000 = 0.01572 => quantizado 0.02
        self._create_full_sale("2.00", "100.00", "100.00", "10.00")

        roi_data = KPIService.get_roi_by_printer()
        self.assertEqual(len(roi_data), 1)
        self.assertEqual(roi_data[0]["roi"], Decimal("0.02"))
        self.assertEqual(roi_data[0]["total_profit"], Decimal("78.60"))

    def test_get_failure_rate(self):
        self.assertEqual(KPIService.get_failure_rate(), Decimal("0.00"))

        # Cria uma success
        self._create_full_sale("2.00", "100.00", "100.00", "10.00", status=ProductionLog.STATUS_SUCCESS)
        # Cria uma falha (não vai render sale, só log de producao)
        self._create_full_sale("1.00", "50.00", "100.00", "10.00", status=ProductionLog.STATUS_FAILED)

        # 2 logs, 1 failed = 50%
        rate = KPIService.get_failure_rate()
        self.assertEqual(rate, Decimal("50.00"))

    def test_get_capacity_usage(self):
        # Sem uso
        usage = KPIService.get_capacity_usage()
        self.assertEqual(usage["hours_used"], Decimal("0.00"))
        self.assertEqual(usage["usage_percent"], Decimal("0.00"))

        # Cria logs
        self._create_full_sale("50.00", "100.00", "100.00", "10.00", status=ProductionLog.STATUS_SUCCESS)
        self._create_full_sale("22.00", "50.00", "100.00", "10.00", status=ProductionLog.STATUS_FAILED)

        # 72 horas operadas de impressao. Max 720h = 10%
        usage = KPIService.get_capacity_usage()
        self.assertEqual(usage["hours_used"], Decimal("72.00"))
        self.assertEqual(usage["hours_available"], Decimal("720.00"))
        self.assertEqual(usage["usage_percent"], Decimal("10.00"))

    def test_get_margin_analysis(self):
        # 1 venda a 100 de receita e 78.60 de lucro => Margem 78.60%
        self._create_full_sale("2.00", "100.00", "100.00", "10.00")
        
        # O target do simulation era markup 2 => aprox margem difere.
        # A analise não recalcula, só bate avg_real x avg_expected
        data = KPIService.get_margin_analysis()
        self.assertEqual(data["average_real_margin"], Decimal("78.60"))
        self.assertIn("difference_percent", data)
        self.assertIn("average_expected_margin", data)

    def test_filtros_por_data(self):
        old_date = self.now - timedelta(days=10)
        self.assertEqual(KPIService.get_total_profit(start_date=old_date, end_date=old_date), Decimal("0.00"))
