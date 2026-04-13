"""
Testes da camada de aplicação — OrderService.

Cenários obrigatórios:
    1. Conversão simples de orçamento aprovado
    2. Conversão com múltiplos BudgetItems
    3. Erro se orçamento em DRAFT
    4. Erro se orçamento CANCELED
    5. Erro se Order já existe
    6. Rollback em caso de erro
    7. Status inicial IN_PRODUCTION
    8. UniqueConstraint em budget funcionando
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from core.models import CustomUser, SystemConfig
from marketplace.models import SalesChannel
from pricing.application import PriceSimulationService
from production.application import OrderService
from production.models import Material, Order, OrderItem, Printer, Product, ProductMaterial
from sales.application import BudgetService
from sales.models import Budget, BudgetItem, Customer


class OrderServiceTestMixin:
    """Mixin com fixtures para testes do OrderService."""

    def setUp(self):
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
            average_cost_per_unit=Decimal("120.00"),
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

        # SystemConfig
        config = SystemConfig.objects.get_or_create_singleton()
        SystemConfig.objects.filter(pk=config.pk).update(
            failure_rate_percent=Decimal("0.00"),
            kwh_cost=Decimal("0.85"),
        )

        # Simulação
        self.simulation = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.5"),
            target_margin_percent=None,
            user=self.user,
        )

        # Budget APPROVED
        self.budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
            user=self.user,
        )
        self.budget.approve()

    def _create_approved_budget_with_multiple_items(self):
        """Helper: cria budget aprovado com 2 itens."""
        sim2 = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=3,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            user=self.user,
        )
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk, sim2.pk],
            user=self.user,
        )
        budget.approve()
        return budget


# ─────────────────────────────────────────────────
# 1. Conversão simples de orçamento aprovado
# ─────────────────────────────────────────────────

class TestConversaoSimples(OrderServiceTestMixin, TestCase):

    def test_order_criada(self):
        order = OrderService.create_from_budget(
            budget_id=self.budget.pk,
            user=self.user,
        )
        self.assertIsNotNone(order.pk)
        self.assertEqual(Order.objects.count(), 1)

    def test_order_referencia_budget(self):
        order = OrderService.create_from_budget(budget_id=self.budget.pk)
        self.assertEqual(order.budget_id, self.budget.pk)

    def test_created_by_salvo(self):
        order = OrderService.create_from_budget(
            budget_id=self.budget.pk,
            user=self.user,
        )
        self.assertEqual(order.created_by_id, self.user.pk)

    def test_created_by_none(self):
        order = OrderService.create_from_budget(
            budget_id=self.budget.pk,
            user=None,
        )
        self.assertIsNone(order.created_by)


# ─────────────────────────────────────────────────
# 2. Conversão com múltiplos BudgetItems
# ─────────────────────────────────────────────────

class TestMultiplosItems(OrderServiceTestMixin, TestCase):

    def test_order_items_criados(self):
        budget = self._create_approved_budget_with_multiple_items()
        order = OrderService.create_from_budget(budget_id=budget.pk)

        self.assertEqual(OrderItem.objects.filter(order=order).count(), 2)

    def test_order_items_refletem_budget_items(self):
        budget = self._create_approved_budget_with_multiple_items()
        order = OrderService.create_from_budget(budget_id=budget.pk)

        budget_items = list(BudgetItem.objects.filter(budget=budget))
        order_items = list(OrderItem.objects.filter(order=order))

        for bi, oi in zip(budget_items, order_items):
            self.assertEqual(oi.budget_item_id, bi.pk)
            self.assertEqual(oi.product_id, bi.product_id)
            self.assertEqual(oi.quantity, bi.quantity)


# ─────────────────────────────────────────────────
# 3. Erro se orçamento em DRAFT
# ─────────────────────────────────────────────────

class TestErroSeDraft(OrderServiceTestMixin, TestCase):

    def test_draft_lanca_erro(self):
        # Criar budget DRAFT (sem aprovar)
        sim2 = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            user=self.user,
        )
        budget_draft = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[sim2.pk],
        )
        self.assertEqual(budget_draft.status, Budget.STATUS_DRAFT)

        with self.assertRaises(ValidationError):
            OrderService.create_from_budget(budget_id=budget_draft.pk)


# ─────────────────────────────────────────────────
# 4. Erro se orçamento CANCELED
# ─────────────────────────────────────────────────

class TestErroSeCanceled(OrderServiceTestMixin, TestCase):

    def test_canceled_lanca_erro(self):
        sim2 = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            user=self.user,
        )
        budget_canceled = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[sim2.pk],
        )
        budget_canceled.cancel()

        with self.assertRaises(ValidationError):
            OrderService.create_from_budget(budget_id=budget_canceled.pk)


# ─────────────────────────────────────────────────
# 5. Erro se Order já existe
# ─────────────────────────────────────────────────

class TestErroSeOrderJaExiste(OrderServiceTestMixin, TestCase):

    def test_duplicata_lanca_erro(self):
        OrderService.create_from_budget(budget_id=self.budget.pk)

        with self.assertRaises(ValidationError):
            OrderService.create_from_budget(budget_id=self.budget.pk)


# ─────────────────────────────────────────────────
# 6. Rollback em caso de erro
# ─────────────────────────────────────────────────

class TestRollback(OrderServiceTestMixin, TestCase):

    def test_rollback_se_draft(self):
        sim2 = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            user=self.user,
        )
        budget_draft = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[sim2.pk],
        )

        with self.assertRaises(ValidationError):
            OrderService.create_from_budget(budget_id=budget_draft.pk)

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)


# ─────────────────────────────────────────────────
# 7. Status inicial IN_PRODUCTION
# ─────────────────────────────────────────────────

class TestStatusInicial(OrderServiceTestMixin, TestCase):

    def test_status_in_production(self):
        order = OrderService.create_from_budget(budget_id=self.budget.pk)
        self.assertEqual(order.status, Order.STATUS_IN_PRODUCTION)


# ─────────────────────────────────────────────────
# 8. UniqueConstraint em budget
# ─────────────────────────────────────────────────

class TestUniqueConstraint(OrderServiceTestMixin, TestCase):

    def test_unique_via_db(self):
        """OneToOneField garante unicidade no nível do banco."""
        OrderService.create_from_budget(budget_id=self.budget.pk)

        # Tentar criar diretamente no banco (bypass do service)
        with self.assertRaises(IntegrityError):
            Order.objects.create(
                budget=self.budget,
                status=Order.STATUS_IN_PRODUCTION,
            )


# ─────────────────────────────────────────────────
# Testes extras — Transições de status da Order
# ─────────────────────────────────────────────────

class TestTransicoesOrder(OrderServiceTestMixin, TestCase):

    def test_finish(self):
        order = OrderService.create_from_budget(budget_id=self.budget.pk)
        order.finish()
        self.assertEqual(order.status, Order.STATUS_FINISHED)

    def test_deliver_apos_finish(self):
        order = OrderService.create_from_budget(budget_id=self.budget.pk)
        order.finish()
        order.deliver()
        self.assertEqual(order.status, Order.STATUS_DELIVERED)

    def test_deliver_sem_finish_erro(self):
        order = OrderService.create_from_budget(budget_id=self.budget.pk)
        with self.assertRaises(ValidationError):
            order.deliver()

    def test_delete_bloqueado_apos_finish(self):
        order = OrderService.create_from_budget(budget_id=self.budget.pk)
        order.finish()
        with self.assertRaises(ValidationError):
            order.delete()

    def test_delivered_eh_final(self):
        order = OrderService.create_from_budget(budget_id=self.budget.pk)
        order.finish()
        order.deliver()
        with self.assertRaises(ValidationError):
            order.finish()
