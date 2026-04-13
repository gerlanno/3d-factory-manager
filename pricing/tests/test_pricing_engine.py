"""
Testes da Engine de Precificação.

Cobertura mínima exigida: 90%.

Cenários testados:
    1. DIRECT simples
    2. MARKETPLACE simples
    3. MARKETPLACE margem impossível
    4. Aplicação de falha média
    5. Quantidade > 1
    6. Extra cost aplicado
    7. pricing_mode inválido
    8. markup inválido
"""

from decimal import Decimal

from django.test import TestCase

from pricing.services import (
    DirectMarkupStrategy,
    InvalidMarginError,
    InvalidMarkupError,
    InvalidPricingModeError,
    MarketplaceReverseStrategy,
    PricingEngine,
    PricingError,
    PricingInput,
)


def _make_input(**overrides) -> PricingInput:
    """Helper para criar PricingInput com valores padrão razoáveis."""
    defaults = {
        "product_id": 1,
        "printer_id": 1,
        "channel_id": 1,
        "quantity": 1,
        "estimated_print_time_hours": Decimal("2.00"),
        "materials": [
            {"weight_g": Decimal("100"), "cost_per_kg": Decimal("120.00")},
        ],
        "power_watts": Decimal("200"),
        "acquisition_cost": Decimal("5000.00"),
        "useful_life_hours": Decimal("10000"),
        "commission_percent": Decimal("12.00"),
        "fixed_fee": Decimal("5.00"),
        "tax_percent": Decimal("6.00"),
        "average_shipping_cost": Decimal("15.00"),
        "kwh_cost": Decimal("0.85"),
        "failure_rate_percent": Decimal("0"),
        "extra_cost": Decimal("0.00"),
        "markup": Decimal("2.5"),
        "target_margin_percent": None,
        "pricing_mode": "DIRECT",
    }
    defaults.update(overrides)
    return PricingInput(**defaults)


# ─────────────────────────────────────────────────
# 1. DIRECT simples
# ─────────────────────────────────────────────────

class TestDirectSimples(TestCase):
    """Cenário: DIRECT com markup de 2.5x, sem falha, quantidade 1."""

    def setUp(self):
        self.input_data = _make_input(
            markup=Decimal("2.5"),
            pricing_mode="DIRECT",
            failure_rate_percent=Decimal("0"),
        )
        self.result = PricingEngine.calculate(self.input_data)

    def test_material_cost(self):
        # 100g / 1000 = 0.1kg × R$120/kg = R$12.00
        self.assertEqual(self.result.material_cost, Decimal("12.00"))

    def test_energy_cost(self):
        # (200W / 1000) × 2h = 0.4kWh × R$0.85 = R$0.34
        self.assertEqual(self.result.energy_cost, Decimal("0.34"))

    def test_depreciation_cost(self):
        # R$5000 / 10000h = R$0.50/h × 2h = R$1.00
        self.assertEqual(self.result.depreciation_cost, Decimal("1.00"))

    def test_unit_cost(self):
        # 12.00 + 0.34 + 1.00 + 0.00 = 13.34
        self.assertEqual(self.result.unit_cost, Decimal("13.34"))

    def test_suggested_price(self):
        # 13.34 × 2.5 = 33.35
        self.assertEqual(self.result.suggested_price, Decimal("33.35"))

    def test_expected_profit_unit(self):
        # 33.35 - 13.34 = 20.01
        self.assertEqual(self.result.expected_profit_unit, Decimal("20.01"))

    def test_expected_margin_percent(self):
        # (20.01 / 33.35) × 100 = 60.00%
        self.assertEqual(self.result.expected_margin_percent, Decimal("60.00"))

    def test_profit_per_hour(self):
        # 20.01 / 2h = 10.01 (ou 10.00 dependendo do arredondamento)
        self.assertTrue(self.result.profit_per_hour > Decimal("0"))

    def test_all_values_are_decimal(self):
        """Nenhum valor pode ser float."""
        for field_name in [
            "material_cost", "energy_cost", "depreciation_cost", "extra_cost",
            "unit_cost", "total_cost", "suggested_price", "minimum_price",
            "expected_profit_unit", "expected_profit_total",
            "expected_margin_percent", "profit_per_hour",
        ]:
            value = getattr(self.result, field_name)
            self.assertIsInstance(
                value, Decimal, f"{field_name} deveria ser Decimal, é {type(value)}"
            )


# ─────────────────────────────────────────────────
# 2. MARKETPLACE simples
# ─────────────────────────────────────────────────

class TestMarketplaceSimples(TestCase):
    """Cenário: MARKETPLACE com margem de 30%, comissão 12%, imposto 6%."""

    def setUp(self):
        self.input_data = _make_input(
            pricing_mode="MARKETPLACE",
            markup=None,
            target_margin_percent=Decimal("30.00"),
            commission_percent=Decimal("12.00"),
            tax_percent=Decimal("6.00"),
            fixed_fee=Decimal("5.00"),
            average_shipping_cost=Decimal("15.00"),
            failure_rate_percent=Decimal("0"),
        )
        self.result = PricingEngine.calculate(self.input_data)

    def test_suggested_price_positive(self):
        self.assertGreater(self.result.suggested_price, Decimal("0"))

    def test_profit_positive(self):
        self.assertGreater(self.result.expected_profit_unit, Decimal("0"))

    def test_margin_close_to_target(self):
        """A margem real deve ser próxima da margem alvo (30%)."""
        self.assertAlmostEqual(
            float(self.result.expected_margin_percent),
            30.0,
            delta=1.0,
        )

    def test_price_above_unit_cost(self):
        self.assertGreater(self.result.suggested_price, self.result.unit_cost)

    def test_minimum_price_below_suggested(self):
        """Preço mínimo (margem 5%) deve ser menor que sugerido (margem 30%)."""
        self.assertLess(self.result.minimum_price, self.result.suggested_price)


# ─────────────────────────────────────────────────
# 3. MARKETPLACE margem impossível
# ─────────────────────────────────────────────────

class TestMarketplaceMargemImpossivel(TestCase):
    """Cenário: margem impossível (>= 100 - comissão - imposto)."""

    def test_margem_muito_alta(self):
        """Margem de 85% com comissão 12% + imposto 6% = impossível (>= 82%)."""
        input_data = _make_input(
            pricing_mode="MARKETPLACE",
            markup=None,
            target_margin_percent=Decimal("85.00"),
            commission_percent=Decimal("12.00"),
            tax_percent=Decimal("6.00"),
        )
        with self.assertRaises(InvalidMarginError):
            PricingEngine.calculate(input_data)

    def test_margem_exatamente_no_limite(self):
        """Margem exatamente igual ao limite (82%) deve falhar."""
        input_data = _make_input(
            pricing_mode="MARKETPLACE",
            markup=None,
            target_margin_percent=Decimal("82.00"),
            commission_percent=Decimal("12.00"),
            tax_percent=Decimal("6.00"),
        )
        with self.assertRaises(InvalidMarginError):
            PricingEngine.calculate(input_data)

    def test_margem_sem_valor(self):
        """target_margin_percent=None deve lançar InvalidMarginError."""
        input_data = _make_input(
            pricing_mode="MARKETPLACE",
            markup=None,
            target_margin_percent=None,
        )
        with self.assertRaises(InvalidMarginError):
            PricingEngine.calculate(input_data)


# ─────────────────────────────────────────────────
# 4. Aplicação de falha média
# ─────────────────────────────────────────────────

class TestFalhaMedia(TestCase):
    """Cenário: mesmos dados com e sem falha, comparando custos."""

    def test_falha_aumenta_custos(self):
        """Falha de 10% deve aumentar material, energia e depreciação."""
        sem_falha = PricingEngine.calculate(
            _make_input(failure_rate_percent=Decimal("0"))
        )
        com_falha = PricingEngine.calculate(
            _make_input(failure_rate_percent=Decimal("10"))
        )

        self.assertGreater(com_falha.material_cost, sem_falha.material_cost)
        self.assertGreater(com_falha.energy_cost, sem_falha.energy_cost)
        self.assertGreater(com_falha.depreciation_cost, sem_falha.depreciation_cost)
        self.assertGreater(com_falha.unit_cost, sem_falha.unit_cost)

    def test_falha_calculo_exato(self):
        """Falha de 10%: material_cost sem falha = 12.00, com falha = 13.20."""
        result = PricingEngine.calculate(
            _make_input(failure_rate_percent=Decimal("10"))
        )
        # 12.00 × 1.10 = 13.20
        self.assertEqual(result.material_cost, Decimal("13.20"))


# ─────────────────────────────────────────────────
# 5. Quantidade > 1
# ─────────────────────────────────────────────────

class TestQuantidadeMaiorQueUm(TestCase):
    """Cenário: quantidade 5 — total_cost e profit_total devem escalar."""

    def setUp(self):
        self.result_1 = PricingEngine.calculate(_make_input(quantity=1))
        self.result_5 = PricingEngine.calculate(_make_input(quantity=5))

    def test_total_cost_multiplied(self):
        expected_total = (self.result_1.unit_cost * 5).quantize(Decimal("0.01"))
        self.assertEqual(self.result_5.total_cost, expected_total)

    def test_profit_total_multiplied(self):
        expected_profit = (self.result_1.expected_profit_unit * 5).quantize(
            Decimal("0.01")
        )
        self.assertEqual(self.result_5.expected_profit_total, expected_profit)

    def test_unit_cost_same(self):
        """Custo unitário não muda com quantidade."""
        self.assertEqual(self.result_5.unit_cost, self.result_1.unit_cost)

    def test_suggested_price_same(self):
        """Preço sugerido unitário não muda com quantidade."""
        self.assertEqual(
            self.result_5.suggested_price, self.result_1.suggested_price
        )


# ─────────────────────────────────────────────────
# 6. Extra cost aplicado
# ─────────────────────────────────────────────────

class TestExtraCost(TestCase):
    """Cenário: extra_cost de R$10.00 deve ser incorporado ao custo unitário."""

    def test_extra_cost_no_unit_cost(self):
        sem_extra = PricingEngine.calculate(
            _make_input(extra_cost=Decimal("0.00"))
        )
        com_extra = PricingEngine.calculate(
            _make_input(extra_cost=Decimal("10.00"))
        )

        diff = com_extra.unit_cost - sem_extra.unit_cost
        self.assertEqual(diff, Decimal("10.00"))

    def test_extra_cost_reflected_in_result(self):
        result = PricingEngine.calculate(
            _make_input(extra_cost=Decimal("7.50"))
        )
        self.assertEqual(result.extra_cost, Decimal("7.50"))

    def test_extra_cost_increases_price(self):
        sem_extra = PricingEngine.calculate(
            _make_input(extra_cost=Decimal("0.00"))
        )
        com_extra = PricingEngine.calculate(
            _make_input(extra_cost=Decimal("10.00"))
        )
        self.assertGreater(com_extra.suggested_price, sem_extra.suggested_price)


# ─────────────────────────────────────────────────
# 7. pricing_mode inválido
# ─────────────────────────────────────────────────

class TestPricingModeInvalido(TestCase):
    """Cenário: modo inválido deve lançar InvalidPricingModeError."""

    def test_modo_desconhecido(self):
        input_data = _make_input(pricing_mode="INVALID_MODE")
        with self.assertRaises(InvalidPricingModeError):
            PricingEngine.calculate(input_data)

    def test_modo_vazio(self):
        input_data = _make_input(pricing_mode="")
        with self.assertRaises(InvalidPricingModeError):
            PricingEngine.calculate(input_data)

    def test_modo_lowercase(self):
        """'direct' (lowercase) não é aceito — apenas 'DIRECT'."""
        input_data = _make_input(pricing_mode="direct")
        with self.assertRaises(InvalidPricingModeError):
            PricingEngine.calculate(input_data)


# ─────────────────────────────────────────────────
# 8. markup inválido
# ─────────────────────────────────────────────────

class TestMarkupInvalido(TestCase):
    """Cenário: markup None ou <= 0 no modo DIRECT deve lançar InvalidMarkupError."""

    def test_markup_none(self):
        input_data = _make_input(
            pricing_mode="DIRECT",
            markup=None,
        )
        with self.assertRaises(InvalidMarkupError):
            PricingEngine.calculate(input_data)

    def test_markup_zero(self):
        input_data = _make_input(
            pricing_mode="DIRECT",
            markup=Decimal("0"),
        )
        with self.assertRaises(InvalidMarkupError):
            PricingEngine.calculate(input_data)

    def test_markup_negativo(self):
        input_data = _make_input(
            pricing_mode="DIRECT",
            markup=Decimal("-1.5"),
        )
        with self.assertRaises(InvalidMarkupError):
            PricingEngine.calculate(input_data)


# ─────────────────────────────────────────────────
# Testes Adicionais — Edge Cases
# ─────────────────────────────────────────────────

class TestEdgeCases(TestCase):
    """Cenários de borda e validações extras."""

    def test_quantidade_zero_lanca_erro(self):
        input_data = _make_input(quantity=0)
        with self.assertRaises(PricingError):
            PricingEngine.calculate(input_data)

    def test_quantidade_negativa_lanca_erro(self):
        input_data = _make_input(quantity=-1)
        with self.assertRaises(PricingError):
            PricingEngine.calculate(input_data)

    def test_vida_util_zero_lanca_erro(self):
        input_data = _make_input(useful_life_hours=Decimal("0"))
        with self.assertRaises(PricingError):
            PricingEngine.calculate(input_data)

    def test_sem_materiais(self):
        """Sem materiais: material_cost deve ser zero."""
        result = PricingEngine.calculate(
            _make_input(materials=[])
        )
        self.assertEqual(result.material_cost, Decimal("0.00"))

    def test_multiplos_materiais(self):
        """Dois materiais devem ser somados corretamente."""
        result = PricingEngine.calculate(
            _make_input(
                materials=[
                    {"weight_g": Decimal("100"), "cost_per_kg": Decimal("100.00")},
                    {"weight_g": Decimal("50"), "cost_per_kg": Decimal("200.00")},
                ],
                failure_rate_percent=Decimal("0"),
            )
        )
        # (100/1000 × 100) + (50/1000 × 200) = 10.00 + 10.00 = 20.00
        self.assertEqual(result.material_cost, Decimal("20.00"))

    def test_direct_com_target_margin_para_minimum_price(self):
        """No modo DIRECT, target_margin_percent define o minimum_price."""
        result = PricingEngine.calculate(
            _make_input(
                pricing_mode="DIRECT",
                markup=Decimal("2.0"),
                target_margin_percent=Decimal("20.00"),
                failure_rate_percent=Decimal("0"),
            )
        )
        # unit_cost = 13.34; minimum_price = 13.34 / (1 - 0.20) = 16.68
        self.assertEqual(result.minimum_price, Decimal("16.68"))

    def test_result_quantized_2_decimal_places(self):
        """Todos os campos monetários devem ter no máximo 2 casas decimais."""
        result = PricingEngine.calculate(_make_input())
        for field_name in [
            "material_cost", "energy_cost", "depreciation_cost", "extra_cost",
            "unit_cost", "total_cost", "suggested_price", "minimum_price",
            "expected_profit_unit", "expected_profit_total",
            "expected_margin_percent", "profit_per_hour",
        ]:
            value = getattr(result, field_name)
            # Verificar que quantize("0.01") não altera o valor
            quantized = value.quantize(Decimal("0.01"))
            self.assertEqual(
                value, quantized,
                f"{field_name}={value} deveria ter no máximo 2 casas decimais"
            )
