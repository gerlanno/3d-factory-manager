"""
Testes do Model MaterialPurchase.

Cobertura mínima exigida: 90%.

Cenários testados:
    1. Cálculo correto do custo por unidade
    2. Atualização automática de Material.average_cost_per_unit
    3. Erro se total_quantity <= 0
    4. Erro se total_quantity == 0
    5. Precisão Decimal (sem float)
    6. Múltiplas compras — apenas a última atualiza o custo
    7. Histórico de compras preservado após múltiplas compras
    8. remaining_quantity inicializado com total_quantity
    9. Custo total zero é aceito (doação / brinde)
    10. Custo total negativo lança erro
"""

from decimal import Decimal
from datetime import date

from django.core.exceptions import ValidationError
from django.test import TestCase

from production.models import Material, MaterialPurchase


def _make_material(**kwargs) -> Material:
    """Helper para criar um Material de teste."""
    defaults = {
        "name": "Filamento PLA Teste",
        "base_unit": "g",
    }
    defaults.update(kwargs)
    return Material.objects.create(**defaults)


def _make_purchase(material: Material, **kwargs) -> MaterialPurchase:
    """Helper para criar uma MaterialPurchase válida."""
    defaults = {
        "material": material,
        "total_cost": Decimal("120.00"),
        "total_quantity": Decimal("1000.000"),
        "purchase_date": date.today(),
    }
    defaults.update(kwargs)
    return MaterialPurchase(**defaults)


class TestMaterialPurchaseCalculo(TestCase):
    """Cenário: Cálculo correto do custo por unidade."""

    def setUp(self):
        self.material = _make_material()
        self.purchase = _make_purchase(
            self.material,
            total_cost=Decimal("120.00"),
            total_quantity=Decimal("1000.000"),
        )
        self.purchase.save()

    def test_calculated_unit_cost_correto(self):
        """120.00 / 1000.000 = 0.12 por grama."""
        self.assertEqual(
            self.purchase.calculated_unit_cost,
            Decimal("0.120000"),
        )

    def test_precisao_6_casas_decimais(self):
        """O resultado deve ter exatamente 6 casas decimais."""
        quantized = self.purchase.calculated_unit_cost.quantize(Decimal("0.000001"))
        self.assertEqual(self.purchase.calculated_unit_cost, quantized)

    def test_resultado_e_decimal(self):
        """calculated_unit_cost deve ser Decimal, nunca float."""
        self.assertIsInstance(self.purchase.calculated_unit_cost, Decimal)


class TestMaterialPurchaseAtualizaMaterial(TestCase):
    """Cenário: Atualização automática de Material.average_cost_per_unit."""

    def setUp(self):
        self.material = _make_material()

    def test_material_custo_atualizado(self):
        """Após salvar uma compra, o material deve ter o custo atualizado."""
        purchase = _make_purchase(
            self.material,
            total_cost=Decimal("50.00"),
            total_quantity=Decimal("500.000"),
        )
        purchase.save()

        # Recarregar material do banco para verificar atualização
        self.material.refresh_from_db()
        # 50.00 / 500.000 = 0.100000
        self.assertEqual(self.material.average_cost_per_unit, Decimal("0.100000"))

    def test_tipo_decimal(self):
        """average_cost_per_unit do Material deve ser Decimal."""
        purchase = _make_purchase(self.material, total_cost=Decimal("100.00"), total_quantity=Decimal("1000"))
        purchase.save()
        self.material.refresh_from_db()
        self.assertIsInstance(self.material.average_cost_per_unit, Decimal)


class TestMaterialPurchaseValidacaoQuantidade(TestCase):
    """Cenário: Validação de total_quantity."""

    def setUp(self):
        self.material = _make_material()

    def test_quantidade_zero_lanca_erro(self):
        """quantidade = 0 deve lançar ValidationError."""
        purchase = _make_purchase(
            self.material,
            total_quantity=Decimal("0"),
        )
        with self.assertRaises(ValidationError) as ctx:
            purchase.save()
        self.assertIn("total_quantity", ctx.exception.message_dict)

    def test_quantidade_negativa_lanca_erro(self):
        """quantidade negativa deve lançar ValidationError."""
        purchase = _make_purchase(
            self.material,
            total_quantity=Decimal("-100.000"),
        )
        with self.assertRaises(ValidationError) as ctx:
            purchase.save()
        self.assertIn("total_quantity", ctx.exception.message_dict)

    def test_custo_negativo_lanca_erro(self):
        """total_cost negativo deve lançar ValidationError."""
        purchase = _make_purchase(
            self.material,
            total_cost=Decimal("-10.00"),
        )
        with self.assertRaises(ValidationError) as ctx:
            purchase.save()
        self.assertIn("total_cost", ctx.exception.message_dict)

    def test_custo_zero_aceito(self):
        """Custo zero deve ser aceito (ex: doação/brinde)."""
        purchase = _make_purchase(
            self.material,
            total_cost=Decimal("0.00"),
            total_quantity=Decimal("500.000"),
        )
        purchase.save()
        self.assertEqual(purchase.calculated_unit_cost, Decimal("0.000000"))


class TestMaterialPurchaseMultiplasCompras(TestCase):
    """Cenário: Múltiplas compras atualizam o custo com a última compra."""

    def setUp(self):
        self.material = _make_material()

    def test_segunda_compra_recalcula_custo_medio_ponderado(self):
        """
        A segunda compra recalcula o custo médio ponderado.

        Exemplo:
            1ª compra: 1000g @ R$0,12/g  (estoque=0 → custo_medio=0.12)
            2ª compra: 1000g @ R$0,20/g
            novo_custo_medio = (1000*0.12 + 1000*0.20) / 2000 = 0.16
        """
        # Estoque inicial do material = 0 → primeira compra define o custo médio
        p1 = _make_purchase(
            self.material,
            total_cost=Decimal("120.00"),
            total_quantity=Decimal("1000.000"),
        )
        p1.save()

        # Segunda compra com custo unitário diferente
        p2 = _make_purchase(
            self.material,
            total_cost=Decimal("200.00"),
            total_quantity=Decimal("1000.000"),
        )
        p2.save()

        self.material.refresh_from_db()
        # (1000 * 0.12 + 1000 * 0.20) / 2000 = 320 / 2000 = 0.160000
        self.assertEqual(self.material.average_cost_per_unit, Decimal("0.160000"))

    def test_historico_preservado(self):
        """Ambas as compras devem existir no banco após duas inserções."""
        p1 = _make_purchase(self.material, total_cost=Decimal("120.00"))
        p1.save()

        p2 = _make_purchase(self.material, total_cost=Decimal("200.00"))
        p2.save()

        total_purchases = MaterialPurchase.objects.filter(material=self.material).count()
        self.assertEqual(total_purchases, 2)

    def test_historico_primeira_compra_intacto(self):
        """O calculated_unit_cost da primeira compra não pode ser alterado."""
        p1 = _make_purchase(self.material, total_cost=Decimal("120.00"))
        p1.save()
        custo_original = p1.calculated_unit_cost

        # Salva segunda compra com custo diferente
        p2 = _make_purchase(self.material, total_cost=Decimal("400.00"))
        p2.save()

        p1.refresh_from_db()
        self.assertEqual(p1.calculated_unit_cost, custo_original)


class TestMaterialPurchaseRemainingQuantity(TestCase):
    """Cenário: remaining_quantity é inicializado corretamente."""

    def setUp(self):
        self.material = _make_material()

    def test_remaining_inicializado_com_total(self):
        """Se não fornecido, remaining_quantity = total_quantity."""
        purchase = _make_purchase(
            self.material,
            total_quantity=Decimal("500.000"),
        )
        purchase.save()
        self.assertEqual(purchase.remaining_quantity, Decimal("500.000"))

    def test_remaining_custom_aceito(self):
        """Se fornecido explicitamente, remaining_quantity deve ser preservado."""
        purchase = _make_purchase(
            self.material,
            total_quantity=Decimal("500.000"),
        )
        purchase.remaining_quantity = Decimal("250.000")
        purchase.save()
        self.assertEqual(purchase.remaining_quantity, Decimal("250.000"))


class TestMaterialPurchasePrecisaoDecimal(TestCase):
    """Cenário: Precisão Decimal em divisões não exatas."""

    def setUp(self):
        self.material = _make_material()

    def test_divisao_nao_exata_arredondada(self):
        """10.00 / 3.000 = 3.333333... deve ser arredondado para 6 casas."""
        purchase = _make_purchase(
            self.material,
            total_cost=Decimal("10.00"),
            total_quantity=Decimal("3.000"),
        )
        purchase.save()

        # 10 / 3 = 3.333333 (6 casas, ROUND_HALF_UP)
        self.assertEqual(purchase.calculated_unit_cost, Decimal("3.333333"))

    def test_nenhum_campo_e_float(self):
        """Nenhum campo retornado deve ser float."""
        purchase = _make_purchase(self.material)
        purchase.save()

        self.assertIsInstance(purchase.calculated_unit_cost, Decimal)
        self.assertIsInstance(purchase.total_cost, Decimal)
        self.assertIsInstance(purchase.total_quantity, Decimal)
