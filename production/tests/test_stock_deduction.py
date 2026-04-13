"""
Testes de Baixa de Estoque na Produção.

Cobertura dos cenários:
    1. Baixa correta usando consumo estimado (BOM).
    2. Baixa correta usando consumo real informado manualmente.
    3. Bloqueio quando saldo insuficiente.
    4. Estoque nunca fica negativo.
    5. Consumo real negativo bloqueado.
    6. Precisão Decimal mantida na subtração.
    7. Atomicidade: erro reverte estoque.
    8. Status FAILED também desconta estoque.
    9. Status REPRINT também desconta estoque.
   10. estimated_material_consumption e actual_material_consumed salvos corretamente.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from core.models import CustomUser, SystemConfig
from marketplace.models import SalesChannel
from pricing.application import PriceSimulationService
from production.application import OrderService, ProductionService
from production.models import Material, Order, OrderItem, Printer, Product, ProductionLog, ProductMaterial
from sales.application import BudgetService
from sales.models import Customer


class StockDeductionMixin:
    """Mixin com infraestrutura completa para testes de baixa de estoque."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(username="stock_user", password="pass")

        self.printer = Printer.objects.create(
            name="Ender Stock",
            power_watts=Decimal("200.00"),
            acquisition_cost=Decimal("5000.00"),
            useful_life_hours=Decimal("10000.00"),
            is_active=True,
        )

        # Material com estoque inicial de 500g
        self.material = Material.objects.create(
            name="Filamento Stock",
            base_unit="g",
            average_cost_per_unit=Decimal("0.10"),
            stock_quantity=Decimal("500.000"),
        )

        self.product = Product.objects.create(
            name="Peça Teste",
            sku="STK-001",
            sale_price=Decimal("30.00"),
            estimated_print_time_hours=Decimal("1.00"),
        )

        # BOM: 100g por peça
        ProductMaterial.objects.create(
            product=self.product,
            material=self.material,
            quantity=Decimal("100.0000"),
        )

        self.channel = SalesChannel.objects.create(
            name="Canal Stock",
            pricing_mode="DIRECT",
            fee_percent=Decimal("0"),
            tax_percent=Decimal("0"),
            fixed_fee=Decimal("0"),
            average_shipping_cost=Decimal("0"),
        )

        config = SystemConfig.objects.get_or_create_singleton()
        SystemConfig.objects.filter(pk=config.pk).update(
            failure_rate_percent=Decimal("0.00"),
            kwh_cost=Decimal("0.85"),
        )

        self.customer = Customer.objects.create(name="Cliente Stock", email="stock@test.com")

        # Criar simulação → budget → ordem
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
            client_id=self.customer.pk,
            channel_id=self.channel.pk,
            simulation_ids=[sim.pk],
            user=self.user,
        )
        budget.approve()

        self.order = OrderService.create_from_budget(budget_id=budget.pk)
        self.order_item = self.order.items.first()
        self.now = timezone.now()

    def _register(self, **kwargs):
        """Helper para chamar ProductionService com defaults."""
        defaults = {
            "order_item_id": self.order_item.pk,
            "printer_id": self.printer.pk,
            "material_id": self.material.pk,
            "actual_print_time_hours": Decimal("1.00"),
            "actual_material_used": Decimal("100.000"),
            "status": "SUCCESS",
            "started_at": self.now,
        }
        defaults.update(kwargs)
        return ProductionService.register_production_log(**defaults)


class TestBaixaEstoqueEstimado(StockDeductionMixin, TestCase):
    """Cenário 1: Baixa usa consumo estimado quando actual_material_consumed não informado."""

    def test_estoque_decrementado_com_estimado(self):
        """Estoque deve ser reduzido pelo consumo estimado da BOM (100g × 1 item)."""
        self._register()

        self.material.refresh_from_db()
        # 500 - 100 = 400
        self.assertEqual(self.material.stock_quantity, Decimal("400.000"))

    def test_consumo_estimado_salvo_no_log(self):
        """estimated_material_consumption deve ser salvo no log."""
        log = self._register()
        self.assertEqual(log.estimated_material_consumption, Decimal("100.000"))

    def test_actual_consumed_igual_estimado_quando_nao_informado(self):
        """actual_material_consumed deve ser igual ao estimado quando não informado."""
        log = self._register()
        self.assertEqual(log.actual_material_consumed, Decimal("100.000"))


class TestBaixaEstoqueManual(StockDeductionMixin, TestCase):
    """Cenário 2: Baixa usa consumo real informado manualmente."""

    def test_estoque_decrementado_com_consumo_real(self):
        """Estoque deve ser reduzido pelo consumo real informado."""
        self._register(actual_material_consumed=Decimal("80.000"))

        self.material.refresh_from_db()
        # 500 - 80 = 420
        self.assertEqual(self.material.stock_quantity, Decimal("420.000"))

    def test_actual_consumed_salvo_corretamente(self):
        """actual_material_consumed deve refletir o valor informado manualmente."""
        log = self._register(actual_material_consumed=Decimal("75.000"))
        self.assertEqual(log.actual_material_consumed, Decimal("75.000"))

    def test_estimado_permanece_correto_independente_do_real(self):
        """O estimado não muda mesmo quando o real é informado manualmente."""
        log = self._register(actual_material_consumed=Decimal("120.000"))
        self.assertEqual(log.estimated_material_consumption, Decimal("100.000"))


class TestBloqueioEstoqueInsuficiente(StockDeductionMixin, TestCase):
    """Cenários 3 e 4: Bloqueio e proteção contra estoque negativo."""

    def test_erro_se_saldo_insuficiente(self):
        """Deve lançar ValidationError se consumo > stock_quantity."""
        Material.objects.filter(pk=self.material.pk).update(stock_quantity=Decimal("50.000"))

        with self.assertRaises(ValidationError) as ctx:
            self._register()  # consumo estimado = 100g, saldo = 50g

        self.assertIn("Estoque insuficiente", str(ctx.exception))
        self.assertIn("Filamento Stock", str(ctx.exception))

    def test_estoque_nunca_negativo(self):
        """Após bloqueio, estoque deve permanecer inalterado."""
        estoque_antes = Decimal("50.000")
        Material.objects.filter(pk=self.material.pk).update(stock_quantity=estoque_antes)

        try:
            self._register()
        except ValidationError:
            pass

        self.material.refresh_from_db()
        self.assertEqual(self.material.stock_quantity, estoque_antes)

    def test_consumo_real_negativo_bloqueado(self):
        """Consumo real negativo deve lançar ValidationError."""
        with self.assertRaises(ValidationError) as ctx:
            self._register(actual_material_consumed=Decimal("-10"))
        self.assertIn("negativo", str(ctx.exception))


class TestPrecisaoDecimal(StockDeductionMixin, TestCase):
    """Cenário 5: Precisão Decimal mantida na subtração de estoque."""

    def test_subtracao_decimal_precisa(self):
        """Subtração deve usar Decimal sem arredondamento desnecessário."""
        self._register(actual_material_consumed=Decimal("33.333"))

        self.material.refresh_from_db()
        # 500.000 - 33.333 = 466.667
        self.assertEqual(self.material.stock_quantity, Decimal("466.667"))

    def test_stock_quantity_e_decimal(self):
        """stock_quantity pós-baixa deve ser instância de Decimal."""
        self._register()
        self.material.refresh_from_db()
        self.assertIsInstance(self.material.stock_quantity, Decimal)


class TestAtomicidade(StockDeductionMixin, TestCase):
    """Cenário 6: Atomicidade — estoque não decrementado se houver erro de validação."""

    def test_estoque_nao_decrementado_se_ordem_invalida(self):
        """
        Se a validação falhar (ex: ordem já finalizada),
        o estoque não deve ser decrementado.
        """
        # Marcar ordem como FINISHED — causará ValidationError na validação
        Order.objects.filter(pk=self.order.pk).update(status=Order.STATUS_FINISHED)

        estoque_antes = Decimal("500.000")

        try:
            self._register()
        except ValidationError:
            pass

        self.material.refresh_from_db()
        self.assertEqual(self.material.stock_quantity, estoque_antes)


class TestStatusDesconta(StockDeductionMixin, TestCase):
    """Cenários 7 e 8: FAILED e REPRINT também consomem estoque."""

    def test_failed_desconta_estoque(self):
        """Status FAILED deve descontar estoque normalmente."""
        self._register(status="FAILED")

        self.material.refresh_from_db()
        self.assertEqual(self.material.stock_quantity, Decimal("400.000"))

    def test_reprint_desconta_estoque(self):
        """Status REPRINT deve descontar estoque normalmente."""
        # Primeiro log (FAILED) consome 100g → saldo = 400
        self._register(status="FAILED")
        self.material.refresh_from_db()
        saldo_apos_falha = self.material.stock_quantity

        # Segundo log (REPRINT) consome mais 100g → saldo = 300
        self._register(status="REPRINT")
        self.material.refresh_from_db()

        self.assertEqual(
            self.material.stock_quantity,
            saldo_apos_falha - Decimal("100.000"),
        )
