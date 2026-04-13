"""
Testes da camada de aplicação — BudgetService.

Cenários obrigatórios:
    1. Criação simples de orçamento
    2. Criação com múltiplas simulações
    3. Validação de canal diferente
    4. Validação de lista vazia
    5. Snapshot correto dos valores
    6. Numeração sequencial crescente
    7. Rollback se alguma validação falhar
    8. Bloqueio de edição após APPROVED
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from core.models import CustomUser, SystemConfig
from marketplace.models import SalesChannel
from pricing.application import PriceSimulationService
from pricing.models import PriceSimulation
from production.models import Material, Printer, Product, ProductMaterial
from sales.application import BudgetService
from sales.models import Budget, BudgetItem, Customer


class BudgetServiceTestMixin:
    """Mixin com fixtures compartilhadas para os testes do BudgetService."""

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

        # Configurar SystemConfig
        config = SystemConfig.objects.get_or_create_singleton()
        SystemConfig.objects.filter(pk=config.pk).update(
            failure_rate_percent=Decimal("0.00"),
            kwh_cost=Decimal("0.85"),
        )

        # Criar uma simulação de preço padrão
        self.simulation = PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=1,
            markup=Decimal("2.5"),
            target_margin_percent=None,
            extra_cost=Decimal("0.00"),
            user=self.user,
        )

    def _create_extra_simulation(self, quantity=2, extra_cost=Decimal("5.00")):
        """Helper: cria segunda simulação no mesmo canal."""
        return PriceSimulationService.create_simulation(
            product_id=self.product.pk,
            printer_id=self.printer.pk,
            channel_id=self.channel.pk,
            quantity=quantity,
            markup=Decimal("2.0"),
            target_margin_percent=None,
            extra_cost=extra_cost,
            user=self.user,
        )


# ─────────────────────────────────────────────────
# 1. Criação simples de orçamento
# ─────────────────────────────────────────────────

class TestCriacaoSimples(BudgetServiceTestMixin, TestCase):

    def test_budget_criado(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
            user=self.user,
        )
        self.assertIsNotNone(budget.pk)
        self.assertEqual(Budget.objects.count(), 1)

    def test_budget_status_draft(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        self.assertEqual(budget.status, Budget.STATUS_DRAFT)

    def test_budget_references(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
            user=self.user,
        )
        self.assertEqual(budget.client_id, self.client.pk)
        self.assertEqual(budget.channel_id, self.channel.pk)
        self.assertEqual(budget.created_by_id, self.user.pk)

    def test_budget_item_criado(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        self.assertEqual(BudgetItem.objects.filter(budget=budget).count(), 1)


# ─────────────────────────────────────────────────
# 2. Criação com múltiplas simulações
# ─────────────────────────────────────────────────

class TestMultiplasSimulacoes(BudgetServiceTestMixin, TestCase):

    def test_dois_itens_criados(self):
        sim2 = self._create_extra_simulation()
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk, sim2.pk],
        )
        self.assertEqual(BudgetItem.objects.filter(budget=budget).count(), 2)

    def test_simulacao_duplicada_erro(self):
        with self.assertRaises(ValueError) as ctx:
            BudgetService.create_budget_from_simulations(
                client_id=self.client.pk,
                channel_id=self.channel.pk,
                simulation_ids=[self.simulation.pk, self.simulation.pk],
            )
        self.assertIn("duplicados", str(ctx.exception))


# ─────────────────────────────────────────────────
# 3. Validação de canal diferente
# ─────────────────────────────────────────────────

class TestCanalDiferente(BudgetServiceTestMixin, TestCase):

    def test_simulacao_canal_diferente_erro(self):
        outro_canal = SalesChannel.objects.create(
            name="Mercado Livre",
            pricing_mode="MARKETPLACE",
            fee_percent=Decimal("12.00"),
            tax_percent=Decimal("6.00"),
            fixed_fee=Decimal("5.00"),
            average_shipping_cost=Decimal("15.00"),
        )
        # Simulação criada no canal "Loja Própria", orçamento no "Mercado Livre"
        with self.assertRaises(ValueError) as ctx:
            BudgetService.create_budget_from_simulations(
                client_id=self.client.pk,
                channel_id=outro_canal.pk,
                simulation_ids=[self.simulation.pk],
            )
        self.assertIn("canal", str(ctx.exception).lower())


# ─────────────────────────────────────────────────
# 4. Validação de lista vazia
# ─────────────────────────────────────────────────

class TestListaVazia(BudgetServiceTestMixin, TestCase):

    def test_lista_vazia_erro(self):
        with self.assertRaises(ValueError) as ctx:
            BudgetService.create_budget_from_simulations(
                client_id=self.client.pk,
                channel_id=self.channel.pk,
                simulation_ids=[],
            )
        self.assertIn("vazia", str(ctx.exception).lower())


# ─────────────────────────────────────────────────
# 5. Snapshot correto dos valores
# ─────────────────────────────────────────────────

class TestSnapshotCorreto(BudgetServiceTestMixin, TestCase):

    def test_snapshots_iguais_simulacao(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        item = BudgetItem.objects.filter(budget=budget).first()

        self.assertEqual(item.unit_price_snapshot, self.simulation.suggested_price)
        self.assertEqual(
            item.total_price_snapshot,
            self.simulation.suggested_price * self.simulation.quantity,
        )
        self.assertEqual(
            item.expected_profit_unit_snapshot,
            self.simulation.expected_profit_unit,
        )
        self.assertEqual(
            item.expected_margin_percent_snapshot,
            self.simulation.expected_margin_percent,
        )

    def test_product_e_quantity_corretos(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        item = BudgetItem.objects.filter(budget=budget).first()

        self.assertEqual(item.product_id, self.simulation.product_id)
        self.assertEqual(item.quantity, self.simulation.quantity)


# ─────────────────────────────────────────────────
# 6. Numeração sequencial crescente
# ─────────────────────────────────────────────────

class TestNumeracaoSequencial(BudgetServiceTestMixin, TestCase):

    def test_primeiro_orcamento_numero_1(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        self.assertEqual(budget.sequential_number, 1)

    def test_numeros_crescentes(self):
        sim2 = self._create_extra_simulation()

        b1 = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        b2 = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[sim2.pk],
        )

        self.assertEqual(b1.sequential_number, 1)
        self.assertEqual(b2.sequential_number, 2)

    def test_numero_unico(self):
        """Todos os orçamentos devem ter números distintos."""
        sim2 = self._create_extra_simulation()
        sim3 = self._create_extra_simulation(quantity=3)

        budgets = []
        for sim_id in [self.simulation.pk, sim2.pk, sim3.pk]:
            b = BudgetService.create_budget_from_simulations(
                client_id=self.client.pk,
                channel_id=self.channel.pk,
                simulation_ids=[sim_id],
            )
            budgets.append(b)

        numbers = [b.sequential_number for b in budgets]
        self.assertEqual(len(numbers), len(set(numbers)))


# ─────────────────────────────────────────────────
# 7. Rollback se alguma validação falhar
# ─────────────────────────────────────────────────

class TestRollback(BudgetServiceTestMixin, TestCase):

    def test_rollback_canal_diferente(self):
        outro_canal = SalesChannel.objects.create(
            name="Shopify",
            pricing_mode="DIRECT",
            fee_percent=Decimal("5.00"),
        )
        with self.assertRaises(ValueError):
            BudgetService.create_budget_from_simulations(
                client_id=self.client.pk,
                channel_id=outro_canal.pk,
                simulation_ids=[self.simulation.pk],
            )

        self.assertEqual(Budget.objects.count(), 0)
        self.assertEqual(BudgetItem.objects.count(), 0)

    def test_rollback_simulacao_inexistente(self):
        with self.assertRaises(ValueError):
            BudgetService.create_budget_from_simulations(
                client_id=self.client.pk,
                channel_id=self.channel.pk,
                simulation_ids=[99999],
            )

        self.assertEqual(Budget.objects.count(), 0)


# ─────────────────────────────────────────────────
# 8. Bloqueio de edição após APPROVED
# ─────────────────────────────────────────────────

class TestBloqueioAposAprovacao(BudgetServiceTestMixin, TestCase):

    def test_save_bloqueado_apos_approved(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        budget.approve()

        budget.client = Customer.objects.create(
            name="Outro", email="outro@test.com"
        )
        with self.assertRaises(ValidationError):
            budget.save()

    def test_delete_bloqueado_apos_approved(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        budget.approve()

        with self.assertRaises(ValidationError):
            budget.delete()

    def test_transicao_approved_para_canceled_bloqueada(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        budget.approve()

        with self.assertRaises(ValidationError):
            budget.cancel()

    def test_transicao_draft_para_sent_ok(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        budget.send()
        self.assertEqual(budget.status, Budget.STATUS_SENT)

    def test_transicao_sent_para_approved_ok(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        budget.send()
        budget.approve()
        self.assertEqual(budget.status, Budget.STATUS_APPROVED)

    def test_transicao_sent_para_canceled_ok(self):
        budget = BudgetService.create_budget_from_simulations(
            client_id=self.client.pk,
            channel_id=self.channel.pk,
            simulation_ids=[self.simulation.pk],
        )
        budget.send()
        budget.cancel()
        self.assertEqual(budget.status, Budget.STATUS_CANCELED)
