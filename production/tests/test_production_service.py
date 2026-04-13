"""
Testes da camada de aplicação — ProductionService.

Cenários obrigatórios:
    1. Registro simples SUCCESS
    2. Registro FAILED
    3. Registro REPRINT
    4. Cálculo correto de energia
    5. Cálculo correto de depreciação
    6. Cálculo correto de material
    7. Cálculo com extra_material_cost
    8. Erro se Order não estiver IN_PRODUCTION
    9. Erro se useful_life_hours <= 0
    10. Rollback se erro ocorrer
    11. Soma correta do custo total da Order (calculate_order_real_cost)
    12. Regras do model: não deletar (se != IN_PRODUCTION), não editar após salvar
"""

from datetime import timedelta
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
from sales.models import Budget, BudgetItem, Customer


class ProductionServiceTestMixin:
    """Mixin com fixtures completas até gerar uma OrderItem em IN_PRODUCTION."""

    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username="testuser", password="test123"
        )

        self.printer = Printer.objects.create(
            name="Ender 3 Pro",
            power_watts=Decimal("200.00"),            # 200W = 0.2kW
            acquisition_cost=Decimal("5000.00"),
            useful_life_hours=Decimal("10000.00"),    # => 0.50/h
            is_active=True,
        )

        self.material = Material.objects.create(
            name="PLA Branco",
            base_unit="g",
            average_cost_per_unit=Decimal("0.12"),            # 120 / 1000 = 0.12/g
            stock_quantity=Decimal("10000.000"),              # estoque farto para os testes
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
            quantity=Decimal("100.0000"),
        )

        self.channel = SalesChannel.objects.create(
            name="Loja Própria",
            pricing_mode="DIRECT",
            fee_percent=Decimal("0.00"),
            tax_percent=Decimal("0.00"),
            fixed_fee=Decimal("0.00"),
            average_shipping_cost=Decimal("0.00"),
        )

        self.client = Customer.objects.create(
            name="João Silva",
            email="joao@test.com",
        )

        # Configurar SystemConfig
        config = SystemConfig.objects.get_or_create_singleton()
        SystemConfig.objects.filter(pk=config.pk).update(
            failure_rate_percent=Decimal("0.00"),
            kwh_cost=Decimal("0.85"),
        )

        # Simulação e Budget
        sim = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.5"),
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

        # Order gerada
        self.order = OrderService.create_from_budget(budget_id=budget.pk)
        self.order_item = self.order.items.first()

        self.now = timezone.now()


# ─────────────────────────────────────────────────
# Testes Básicos de Registro
# ─────────────────────────────────────────────────

class TestRegistroSimples(ProductionServiceTestMixin, TestCase):

    def test_registro_success(self):
        log = ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("2.00"),
            actual_material_used=Decimal("100.00"),
            status=ProductionLog.STATUS_SUCCESS,
            started_at=self.now,
        )
        self.assertIsNotNone(log.pk)
        self.assertEqual(log.status, ProductionLog.STATUS_SUCCESS)

    def test_registro_failed(self):
        log = ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("0.50"),
            actual_material_used=Decimal("20.00"),
            status=ProductionLog.STATUS_FAILED,
            started_at=self.now,
        )
        self.assertEqual(log.status, ProductionLog.STATUS_FAILED)

    def test_registro_reprint(self):
        log = ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("2.00"),
            actual_material_used=Decimal("100.00"),
            status=ProductionLog.STATUS_REPRINT,
            started_at=self.now,
        )
        self.assertEqual(log.status, ProductionLog.STATUS_REPRINT)


# ─────────────────────────────────────────────────
# Cálculos Extensivos
# ─────────────────────────────────────────────────

class TestCalculoDeCustos(ProductionServiceTestMixin, TestCase):

    def test_calculo_exato(self):
        """
        Teste de mesa:
        - Tempo = 2 horas
        - Material = 100g
        - Extra = 5.00
        
        # Energia
        Potência = 200W = 0.2kW
        Kwh_cost = 0.85
        Energia = (0.2 * 2.00) * 0.85 = 0.40 * 0.85 = 0.34

        # Depreciação
        Custo = 5000, Vida = 10000 -> 0.50/h
        Deprec_real = 0.50 * 2.00 = 1.00

        # Material
        Used = 100
        CostUnit = 0.12
        Material_real = 100 * 0.12 = 12.00

        # Total
        0.34 + 1.00 + 12.00 + 5.00 = 18.34
        """
        log = ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("2.00"),
            actual_material_used=Decimal("100.00"),
            extra_material_cost=Decimal("5.00"),
            status=ProductionLog.STATUS_SUCCESS,
            started_at=self.now,
        )
        self.assertEqual(log.actual_cost, Decimal("18.34"))

    def test_calculo_sem_extra(self):
        """18.34 - 5.00 = 13.34"""
        log = ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("2.00"),
            actual_material_used=Decimal("100.00"),
            status=ProductionLog.STATUS_SUCCESS,
            started_at=self.now,
        )
        self.assertEqual(log.actual_cost, Decimal("13.34"))


# ─────────────────────────────────────────────────
# Validações e Erros
# ─────────────────────────────────────────────────

class TestErrosEValidacoes(ProductionServiceTestMixin, TestCase):

    def test_erro_se_order_nao_in_production(self):
        self.order.finish()
        
        with self.assertRaises(ValidationError) as ctx:
            ProductionService.register_production_log(
                order_item_id=self.order_item.pk,
                printer_id=self.printer.pk,
                material_id=self.material.pk,
                actual_print_time_hours=Decimal("2.00"),
                actual_material_used=Decimal("100.00"),
                status=ProductionLog.STATUS_SUCCESS,
                started_at=self.now,
            )
        self.assertIn("Apenas ordens em", str(ctx.exception))

    def test_erro_se_material_nao_pertence(self):
        outro_material = Material.objects.create(
            name="ABS Preto", base_unit="g", average_cost_per_unit=Decimal("0.10")
        )

        with self.assertRaises(ValidationError) as ctx:
            ProductionService.register_production_log(
                order_item_id=self.order_item.pk,
                printer_id=self.printer.pk,
                material_id=outro_material.pk,
                actual_print_time_hours=Decimal("2.00"),
                actual_material_used=Decimal("100.00"),
                status=ProductionLog.STATUS_SUCCESS,
                started_at=self.now,
            )
        self.assertIn("não pertence à composição", str(ctx.exception))

    def test_erro_se_useful_life_zero(self):
        self.printer.useful_life_hours = Decimal("0")
        self.printer.save()

        with self.assertRaises(ValidationError) as ctx:
            ProductionService.register_production_log(
                order_item_id=self.order_item.pk,
                printer_id=self.printer.pk,
                material_id=self.material.pk,
                actual_print_time_hours=Decimal("2.00"),
                actual_material_used=Decimal("100.00"),
                status=ProductionLog.STATUS_SUCCESS,
                started_at=self.now,
            )
        self.assertIn("vida útil inválida", str(ctx.exception))

    def test_erro_se_tempo_negativo_ou_zero(self):
        for val in ["0.00", "-1.00"]:
            with self.assertRaises(ValidationError):
                ProductionService.register_production_log(
                    order_item_id=self.order_item.pk,
                    printer_id=self.printer.pk,
                    material_id=self.material.pk,
                    actual_print_time_hours=Decimal(val),
                    actual_material_used=Decimal("100.00"),
                    status=ProductionLog.STATUS_SUCCESS,
                    started_at=self.now,
                )

    def test_rollback_em_erro(self):
        # Passar Material negativo (inválido)
        with self.assertRaises(ValidationError):
            ProductionService.register_production_log(
                order_item_id=self.order_item.pk,
                printer_id=self.printer.pk,
                material_id=self.material.pk,
                actual_print_time_hours=Decimal("2.00"),
                actual_material_used=Decimal("-10.00"),
                status=ProductionLog.STATUS_SUCCESS,
                started_at=self.now,
            )
        
        self.assertEqual(ProductionLog.objects.count(), 0)

    def test_model_nao_permite_salvar_pos_criacao(self):
        log = ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("1.00"),
            actual_material_used=Decimal("10.00"),
            status=ProductionLog.STATUS_FAILED,
            started_at=self.now,
        )

        with self.assertRaises(ValidationError) as ctx:
            log.notes = "Tentando modificar"
            log.save()
        
        self.assertIn("não pode ser editado", str(ctx.exception))


# ─────────────────────────────────────────────────
# Exclusão Bloqueada
# ─────────────────────────────────────────────────

class TestExclusaoLog(ProductionServiceTestMixin, TestCase):

    def test_delete_permitido_se_in_production(self):
        log = ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("1.00"),
            actual_material_used=Decimal("10.00"),
            status=ProductionLog.STATUS_FAILED,
            started_at=self.now,
        )
        self.assertEqual(ProductionLog.objects.count(), 1)
        log.delete()
        self.assertEqual(ProductionLog.objects.count(), 0)

    def test_delete_bloqueado_se_finished(self):
        log = ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("1.00"),
            actual_material_used=Decimal("10.00"),
            status=ProductionLog.STATUS_SUCCESS,
            started_at=self.now,
        )

        self.order.finish()
        
        # Limpar o cache de FK (`log.order` mantém o objeto antigo em memória)
        log.refresh_from_db()

        with self.assertRaises(ValidationError) as ctx:
            log.delete()
        self.assertIn("não pode ser excluído", str(ctx.exception))


# ─────────────────────────────────────────────────
# Agregação Final (Cost)
# ─────────────────────────────────────────────────

class TestAgregacaoTotalCost(ProductionServiceTestMixin, TestCase):

    def test_calculate_order_real_cost_unico(self):
        # 13.34
        ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("2.00"),
            actual_material_used=Decimal("100.00"),
            status=ProductionLog.STATUS_SUCCESS,
            started_at=self.now,
        )

        total = ProductionService.calculate_order_real_cost(self.order.pk)
        self.assertEqual(total, Decimal("13.34"))

    def test_calculate_order_real_cost_multiplo(self):
        # FAILED = Tempo 1h, Material 50g -> Energ(0.17) + Deprec(0.50) + Mat(6.00) = 6.67
        ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("1.00"),
            actual_material_used=Decimal("50.00"),
            status=ProductionLog.STATUS_FAILED,
            started_at=self.now,
        )
        
        # SUCCESS = 13.34
        ProductionService.register_production_log(
            order_item_id=self.order_item.pk,
            printer_id=self.printer.pk,
            material_id=self.material.pk,
            actual_print_time_hours=Decimal("2.00"),
            actual_material_used=Decimal("100.00"),
            status=ProductionLog.STATUS_SUCCESS,
            started_at=self.now + timedelta(hours=1),
        )

        # 13.34 + 6.67 = 20.01
        total = ProductionService.calculate_order_real_cost(self.order.pk)
        self.assertEqual(total, Decimal("20.01"))
