"""
Testes da camada de aplicação — PriceSimulationService.

Cenários obrigatórios:
    1. Criação correta de PriceSimulation
    2. Valores persistidos == PricingResult
    3. Criação de PriceSimulationItem correta
    4. Rollback se engine lançar erro
    5. created_by salvo corretamente
"""

from decimal import Decimal

from django.test import TestCase

from core.models import CustomUser, SystemConfig
from marketplace.models import SalesChannel
from pricing.application import PriceSimulationService
from pricing.models import PriceSimulation, PriceSimulationItem
from pricing.services import InvalidMarkupError, PricingEngine, PricingInput
from production.models import Material, Printer, Product, ProductMaterial


class PriceSimulationServiceTestMixin:
    """Mixin com fixtures compartilhadas para os testes do service."""

    def setUp(self):
        """Cria dados base: impressora, material, produto, canal, config."""
        self.user = CustomUser.objects.create_user(
            username="testuser", password="test123"
        )

        self.printer = Printer.objects.create(
            name="Ender 3 Pro",
            power_watts=Decimal("200.00"),
            acquisition_cost=Decimal("5000.00"),
            useful_life_hours=Decimal("10000.00"),
            is_active=True,
        )

        self.material = Material.objects.create(
            name="PLA Branco",
            base_unit="g",
            average_cost_per_unit=Decimal("120.00"),  # R$/kg
        )

        self.product = Product.objects.create(
            name="Vaso Geométrico",
            description="Vaso decorativo",
            sku="VASO-GEO-001",
            sale_price=Decimal("50.00"),
            estimated_print_time_hours=Decimal("2.00"),
        )

        ProductMaterial.objects.create(
            product=self.product,
            material=self.material,
            quantity=Decimal("100.0000"),  # 100g
        )

        self.channel = SalesChannel.objects.create(
            name="Loja Própria",
            pricing_mode="DIRECT",
            fee_percent=Decimal("0.00"),
            tax_percent=Decimal("0.00"),
            fixed_fee=Decimal("0.00"),
            average_shipping_cost=Decimal("0.00"),
        )

        self.config = SystemConfig.objects.get_or_create_singleton()
        self.config.failure_rate_percent = Decimal("0.00")
        self.config.kwh_cost = Decimal("0.85")
        # save() valida singleton; force_update pois já existe
        SystemConfig.objects.filter(pk=self.config.pk).update(
            failure_rate_percent=Decimal("0.00"),
            kwh_cost=Decimal("0.85"),
        )
        self.config.refresh_from_db()


# ─────────────────────────────────────────────────
# 1. Criação correta de PriceSimulation
# ─────────────────────────────────────────────────

class TestCriacaoCorreta(PriceSimulationServiceTestMixin, TestCase):
    """Cenário: simulação criada com dados válidos."""

    def test_simulacao_criada_no_banco(self):
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.5"),
            target_margin_percent=None,
            extra_cost=Decimal("0.00"),
            user=self.user,
        )
        self.assertIsNotNone(sim.pk)
        self.assertEqual(PriceSimulation.objects.count(), 1)

    def test_campos_de_referencia(self):
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=3,
            markup=Decimal("2.0"),
            target_margin_percent=None,
        )
        self.assertEqual(sim.product_id, self.product.pk)
        self.assertEqual(sim.printer_id, self.printer.pk)
        self.assertEqual(sim.channel_id, self.channel.pk)
        self.assertEqual(sim.quantity, 3)

    def test_nome_gerado(self):
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=2,
            markup=Decimal("2.0"),
            target_margin_percent=None,
        )
        self.assertIn(self.product.name, sim.name)
        self.assertIn("2", sim.name)


# ─────────────────────────────────────────────────
# 2. Valores persistidos == PricingResult
# ─────────────────────────────────────────────────

class TestValoresIguaisEngine(PriceSimulationServiceTestMixin, TestCase):
    """Cenário: todos os campos financeiros da simulação devem
    corresponder exatamente ao PricingResult da Engine."""

    def setUp(self):
        super().setUp()

        # Criar simulação via service
        self.sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.5"),
            target_margin_percent=None,
            extra_cost=Decimal("5.00"),
            user=self.user,
        )

        # Rodar Engine manualmente para comparar
        pm = ProductMaterial.objects.filter(product=self.product).select_related("material").first()
        self.engine_result = PricingEngine.calculate(PricingInput(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            estimated_print_time_hours=self.product.estimated_print_time_hours,
            materials=[{
                "weight_g": pm.quantity,
                "cost_per_kg": pm.material.average_cost_per_unit,
            }],
            power_watts=self.printer.power_watts,
            acquisition_cost=self.printer.acquisition_cost,
            useful_life_hours=self.printer.useful_life_hours,
            commission_percent=self.channel.fee_percent,
            fixed_fee=self.channel.fixed_fee,
            tax_percent=self.channel.tax_percent,
            average_shipping_cost=self.channel.average_shipping_cost,
            kwh_cost=self.config.kwh_cost,
            failure_rate_percent=self.config.failure_rate_percent,
            extra_cost=Decimal("5.00"),
            markup=Decimal("2.5"),
            target_margin_percent=None,
            pricing_mode=self.channel.pricing_mode,
        ))

    def test_material_cost_match(self):
        self.assertEqual(self.sim.total_material_cost, self.engine_result.material_cost)

    def test_energy_cost_match(self):
        self.assertEqual(self.sim.energy_cost, self.engine_result.energy_cost)

    def test_depreciation_cost_match(self):
        self.assertEqual(self.sim.depreciation_cost, self.engine_result.depreciation_cost)

    def test_extra_cost_match(self):
        self.assertEqual(self.sim.extra_cost, self.engine_result.extra_cost)

    def test_unit_cost_match(self):
        self.assertEqual(self.sim.unit_cost, self.engine_result.unit_cost)

    def test_total_cost_match(self):
        self.assertEqual(self.sim.total_cost, self.engine_result.total_cost)

    def test_suggested_price_match(self):
        self.assertEqual(self.sim.suggested_price, self.engine_result.suggested_price)

    def test_minimum_price_match(self):
        self.assertEqual(self.sim.minimum_price, self.engine_result.minimum_price)

    def test_expected_profit_unit_match(self):
        self.assertEqual(self.sim.expected_profit_unit, self.engine_result.expected_profit_unit)

    def test_expected_profit_total_match(self):
        self.assertEqual(self.sim.expected_profit_total, self.engine_result.expected_profit_total)

    def test_expected_margin_percent_match(self):
        self.assertEqual(self.sim.expected_margin_percent, self.engine_result.expected_margin_percent)

    def test_profit_per_hour_match(self):
        self.assertEqual(self.sim.profit_per_hour, self.engine_result.profit_per_hour)


# ─────────────────────────────────────────────────
# 3. Criação de PriceSimulationItem correta
# ─────────────────────────────────────────────────

class TestSimulationItems(PriceSimulationServiceTestMixin, TestCase):
    """Cenário: PriceSimulationItems criados corretamente."""

    def test_item_criado(self):
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
        )
        items = PriceSimulationItem.objects.filter(simulation=sim)
        self.assertEqual(items.count(), 1)

    def test_item_material_correto(self):
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
        )
        item = PriceSimulationItem.objects.filter(simulation=sim).first()
        self.assertEqual(item.material_id, self.material.pk)
        self.assertEqual(item.quantity, Decimal("100.0000"))
        self.assertEqual(item.unit_cost, Decimal("120.0000"))

    def test_multiplos_materiais(self):
        """Produto com 2 materiais gera 2 items."""
        mat2 = Material.objects.create(
            name="PETG Transparente",
            base_unit="g",
            average_cost_per_unit=Decimal("150.00"),
        )
        ProductMaterial.objects.create(
            product=self.product,
            material=mat2,
            quantity=Decimal("50.0000"),
        )

        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
        )
        self.assertEqual(
            PriceSimulationItem.objects.filter(simulation=sim).count(), 2
        )


# ─────────────────────────────────────────────────
# 4. Rollback se engine lançar erro
# ─────────────────────────────────────────────────

class TestRollback(PriceSimulationServiceTestMixin, TestCase):
    """Cenário: se a Engine lançar erro, nenhum dado deve ser persistido."""

    def test_rollback_on_invalid_markup(self):
        """Markup None no modo DIRECT deve causar rollback."""
        with self.assertRaises(InvalidMarkupError):
            PriceSimulationService.create_simulation(
                product_id=self.product.pk,
                printer_id=self.printer.pk,
                channel_id=self.channel.pk,
                quantity=1,
                markup=None,  # Inválido para DIRECT
                target_margin_percent=None,
            )

        # Nenhuma simulação deve ter sido criada
        self.assertEqual(PriceSimulation.objects.count(), 0)
        self.assertEqual(PriceSimulationItem.objects.count(), 0)


# ─────────────────────────────────────────────────
# 5. created_by salvo corretamente
# ─────────────────────────────────────────────────

class TestCreatedBy(PriceSimulationServiceTestMixin, TestCase):
    """Cenário: created_by deve armazenar o usuário passado."""

    def test_com_usuario(self):
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            user=self.user,
        )
        self.assertEqual(sim.created_by, self.user)

    def test_sem_usuario(self):
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            user=None,
        )
        self.assertIsNone(sim.created_by)
