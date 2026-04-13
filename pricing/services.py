"""
Engine de Precificação — 3D Factory Manager.

Módulo puro de cálculo. Não acessa banco, não salva nada, não depende de request.
Recebe PricingInput. Retorna PricingResult.

Arquitetura:
    PricingInput  →  PricingEngine.calculate()  →  PricingResult
                         │
                         ├── Cálculo base (material, energia, depreciação)
                         └── Strategy (DirectMarkup ou MarketplaceReverse)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional


# ─────────────────────────────────────────────────
# Exceções
# ─────────────────────────────────────────────────

class PricingError(Exception):
    """Erro base para a engine de precificação."""


class InvalidMarginError(PricingError):
    """Margem inválida ou impossível de atingir."""


class InvalidMarkupError(PricingError):
    """Markup inválido (None ou <= 0)."""


class InvalidPricingModeError(PricingError):
    """Modo de precificação não reconhecido."""


# ─────────────────────────────────────────────────
# DTOs
# ─────────────────────────────────────────────────

QUANTIZE_2 = Decimal("0.01")


@dataclass(frozen=True)
class PricingInput:
    """
    DTO imutável de entrada para a engine.

    Todos os dados necessários para calcular o preço devem ser passados aqui.
    A engine não acessa banco — todos os valores são pré-carregados.
    """

    # Identificadores (para rastreabilidade do snapshot)
    product_id: int
    printer_id: int
    channel_id: int
    quantity: int

    # Tempo
    estimated_print_time_hours: Decimal

    # Materiais — lista de dicts: {"weight_g": Decimal, "cost_per_kg": Decimal}
    materials: list = field(default_factory=list)

    # Impressora
    power_watts: Decimal = Decimal("0")
    acquisition_cost: Decimal = Decimal("0")
    useful_life_hours: Decimal = Decimal("1")

    # Canal de venda
    commission_percent: Decimal = Decimal("0")
    fixed_fee: Decimal = Decimal("0")
    tax_percent: Decimal = Decimal("0")
    average_shipping_cost: Decimal = Decimal("0")

    # Sistema
    kwh_cost: Decimal = Decimal("0")
    failure_rate_percent: Decimal = Decimal("0")

    # Extra
    extra_cost: Decimal = Decimal("0.00")

    # Modo de precificação
    markup: Optional[Decimal] = None
    target_margin_percent: Optional[Decimal] = None
    pricing_mode: str = "DIRECT"


@dataclass
class PricingResult:
    """
    DTO de saída da engine.
    Todos os valores monetários são quantizados para 2 casas decimais.
    """

    # Custos componentes
    material_cost: Decimal
    energy_cost: Decimal
    depreciation_cost: Decimal
    extra_cost: Decimal

    # Custos agregados
    unit_cost: Decimal
    total_cost: Decimal

    # Preço
    suggested_price: Decimal
    minimum_price: Decimal

    # Lucro
    expected_profit_unit: Decimal
    expected_profit_total: Decimal
    expected_margin_percent: Decimal

    # Eficiência
    profit_per_hour: Decimal

    # Detalhamento por material (com falha aplicada)
    # Lista de dicts: {"weight_g": Decimal, "cost_per_kg": Decimal, "total": Decimal}
    material_details: list = field(default_factory=list)


# ─────────────────────────────────────────────────
# Strategies
# ─────────────────────────────────────────────────

class BasePricingStrategy(ABC):
    """Interface base para estratégias de precificação."""

    @abstractmethod
    def calculate_price(
        self,
        input_data: PricingInput,
        unit_cost: Decimal,
    ) -> dict:
        """
        Calcula preço a partir do custo unitário base.

        Retorna dict com:
            suggested_price, expected_profit_unit,
            expected_margin_percent, minimum_price
        """


class DirectMarkupStrategy(BasePricingStrategy):
    """
    Estratégia de markup direto.

    Preço sugerido = custo unitário × markup.
    Simples e direto para vendas sem canal intermediário.
    """

    # Margem mínima padrão caso target_margin_percent não seja fornecido
    DEFAULT_MINIMUM_MARGIN = Decimal("10")

    def calculate_price(
        self,
        input_data: PricingInput,
        unit_cost: Decimal,
    ) -> dict:
        # Validações
        if input_data.markup is None:
            raise InvalidMarkupError(
                "Campo 'markup' é obrigatório para o modo DIRECT."
            )
        if input_data.markup <= Decimal("0"):
            raise InvalidMarkupError(
                f"Markup deve ser maior que zero. Recebido: {input_data.markup}"
            )

        markup = input_data.markup

        # Preço sugerido
        suggested_price = (unit_cost * markup).quantize(QUANTIZE_2, ROUND_HALF_UP)

        # Lucro unitário
        expected_profit_unit = (suggested_price - unit_cost).quantize(
            QUANTIZE_2, ROUND_HALF_UP
        )

        # Margem percentual
        if suggested_price > Decimal("0"):
            expected_margin_percent = (
                (expected_profit_unit / suggested_price) * Decimal("100")
            ).quantize(QUANTIZE_2, ROUND_HALF_UP)
        else:
            expected_margin_percent = Decimal("0.00")

        # Preço mínimo
        margin = (
            input_data.target_margin_percent
            if input_data.target_margin_percent is not None
            else self.DEFAULT_MINIMUM_MARGIN
        )
        margin_divisor = Decimal("1") - margin / Decimal("100")

        if margin_divisor <= Decimal("0"):
            raise InvalidMarginError(
                f"Margem de {margin}% resulta em divisor impossível (<= 0)."
            )

        minimum_price = (unit_cost / margin_divisor).quantize(
            QUANTIZE_2, ROUND_HALF_UP
        )

        return {
            "suggested_price": suggested_price,
            "expected_profit_unit": expected_profit_unit,
            "expected_margin_percent": expected_margin_percent,
            "minimum_price": minimum_price,
        }


class MarketplaceReverseStrategy(BasePricingStrategy):
    """
    Estratégia reversa para marketplaces.

    Calcula o preço sugerido a partir da margem desejada,
    levando em conta comissão, impostos, taxa fixa e frete médio.

    Fórmula:
        suggested_price = (unit_cost + fixed_fee + avg_shipping)
                          / (1 - commission% - tax% - margin%)
    """

    # Margem mínima para cálculo do minimum_price
    DEFAULT_MINIMUM_MARGIN = Decimal("5")

    def calculate_price(
        self,
        input_data: PricingInput,
        unit_cost: Decimal,
    ) -> dict:
        # Validações
        if input_data.target_margin_percent is None:
            raise InvalidMarginError(
                "Campo 'target_margin_percent' é obrigatório para o modo MARKETPLACE."
            )

        target_margin = input_data.target_margin_percent
        commission = input_data.commission_percent
        tax = input_data.tax_percent

        # Verificar margem impossível: margem < (100 - comissão - imposto)
        max_possible_margin = Decimal("100") - commission - tax
        if target_margin >= max_possible_margin:
            raise InvalidMarginError(
                f"Margem de {target_margin}% é impossível. "
                f"Máximo possível com comissão de {commission}% "
                f"e imposto de {tax}%: {max_possible_margin}%."
            )

        percentual_total = (commission + tax) / Decimal("100")
        margin_decimal = target_margin / Decimal("100")

        divisor = Decimal("1") - percentual_total - margin_decimal
        if divisor <= Decimal("0"):
            raise InvalidMarginError(
                "A combinação de comissão, imposto e margem resulta "
                "em divisor impossível (<= 0)."
            )

        # Preço sugerido
        numerator = unit_cost + input_data.fixed_fee + input_data.average_shipping_cost
        suggested_price = (numerator / divisor).quantize(QUANTIZE_2, ROUND_HALF_UP)

        # Lucro unitário
        deductions = (
            suggested_price * percentual_total
            + input_data.fixed_fee
            + input_data.average_shipping_cost
        )
        expected_profit_unit = (suggested_price - deductions - unit_cost).quantize(
            QUANTIZE_2, ROUND_HALF_UP
        )

        # Margem percentual real
        if suggested_price > Decimal("0"):
            expected_margin_percent = (
                (expected_profit_unit / suggested_price) * Decimal("100")
            ).quantize(QUANTIZE_2, ROUND_HALF_UP)
        else:
            expected_margin_percent = Decimal("0.00")

        # Preço mínimo (com margem mínima)
        min_margin = self.DEFAULT_MINIMUM_MARGIN
        min_margin_decimal = min_margin / Decimal("100")
        min_divisor = Decimal("1") - percentual_total - min_margin_decimal

        if min_divisor <= Decimal("0"):
            # Se margem mínima é impossível, usar custo direto como piso
            minimum_price = (numerator / (Decimal("1") - percentual_total)).quantize(
                QUANTIZE_2, ROUND_HALF_UP
            )
        else:
            minimum_price = (numerator / min_divisor).quantize(
                QUANTIZE_2, ROUND_HALF_UP
            )

        return {
            "suggested_price": suggested_price,
            "expected_profit_unit": expected_profit_unit,
            "expected_margin_percent": expected_margin_percent,
            "minimum_price": minimum_price,
        }


# ─────────────────────────────────────────────────
# Engine Principal
# ─────────────────────────────────────────────────

# Registro de strategies disponíveis
STRATEGIES: dict[str, type[BasePricingStrategy]] = {
    "DIRECT": DirectMarkupStrategy,
    "MARKETPLACE": MarketplaceReverseStrategy,
}


class PricingEngine:
    """
    Engine principal de precificação.

    Pura e determinística: recebe PricingInput, retorna PricingResult.
    Sem acesso a banco, sem side-effects, sem dependência de request.

    Uso:
        result = PricingEngine.calculate(pricing_input)
    """

    @staticmethod
    def calculate(input_data: PricingInput) -> PricingResult:
        """
        Executa cálculo completo de precificação.

        Etapa 1: Cálculo base (material, energia, depreciação)
        Etapa 2: Aplica strategy (DIRECT ou MARKETPLACE)
        Etapa 3: Métricas derivadas (profit_total, profit_per_hour)
        """

        # ── Validações gerais ──
        if input_data.quantity <= 0:
            raise PricingError(
                f"Quantidade deve ser maior que zero. Recebido: {input_data.quantity}"
            )

        if input_data.pricing_mode not in STRATEGIES:
            raise InvalidPricingModeError(
                f"Modo '{input_data.pricing_mode}' não reconhecido. "
                f"Modos válidos: {', '.join(STRATEGIES.keys())}"
            )

        failure_multiplier = Decimal("1") + (
            input_data.failure_rate_percent / Decimal("100")
        )

        # ── Etapa 1: Cálculo Base ──

        # 1. Material
        material_cost_raw = Decimal("0")
        material_details = []
        for mat in input_data.materials:
            weight_g = mat["weight_g"]
            cost_per_kg = mat["cost_per_kg"]
            peso_total_kg = weight_g / Decimal("1000")
            mat_total_raw = peso_total_kg * cost_per_kg
            material_cost_raw += mat_total_raw

            # Total por material com falha aplicada e quantizado
            mat_total_with_failure = (
                mat_total_raw * failure_multiplier
            ).quantize(Decimal("0.0001"), ROUND_HALF_UP)
            material_details.append({
                "weight_g": weight_g,
                "cost_per_kg": cost_per_kg,
                "total": mat_total_with_failure,
            })

        material_cost = (material_cost_raw * failure_multiplier).quantize(
            QUANTIZE_2, ROUND_HALF_UP
        )

        # 2. Energia
        consumo_kwh = (
            input_data.power_watts / Decimal("1000")
        ) * input_data.estimated_print_time_hours
        energy_cost = (consumo_kwh * input_data.kwh_cost * failure_multiplier).quantize(
            QUANTIZE_2, ROUND_HALF_UP
        )

        # 3. Depreciação
        if input_data.useful_life_hours <= Decimal("0"):
            raise PricingError(
                "Vida útil da impressora deve ser maior que zero."
            )

        depreciation_per_hour = (
            input_data.acquisition_cost / input_data.useful_life_hours
        )
        depreciation_cost = (
            depreciation_per_hour
            * input_data.estimated_print_time_hours
            * failure_multiplier
        ).quantize(QUANTIZE_2, ROUND_HALF_UP)

        # 4. Custo extra (passado diretamente, sem falha aplicada)
        extra_cost = input_data.extra_cost.quantize(QUANTIZE_2, ROUND_HALF_UP)

        # 5. Custo unitário
        unit_cost = (
            material_cost + energy_cost + depreciation_cost + extra_cost
        ).quantize(QUANTIZE_2, ROUND_HALF_UP)

        # 6. Custo total
        total_cost = (unit_cost * input_data.quantity).quantize(
            QUANTIZE_2, ROUND_HALF_UP
        )

        # ── Etapa 2: Strategy ──
        strategy_cls = STRATEGIES[input_data.pricing_mode]
        strategy = strategy_cls()
        price_data = strategy.calculate_price(input_data, unit_cost)

        suggested_price = price_data["suggested_price"]
        expected_profit_unit = price_data["expected_profit_unit"]
        expected_margin_percent = price_data["expected_margin_percent"]
        minimum_price = price_data["minimum_price"]

        # ── Etapa 3: Métricas Derivadas ──
        expected_profit_total = (
            expected_profit_unit * input_data.quantity
        ).quantize(QUANTIZE_2, ROUND_HALF_UP)

        if input_data.estimated_print_time_hours > Decimal("0"):
            profit_per_hour = (
                expected_profit_unit / input_data.estimated_print_time_hours
            ).quantize(QUANTIZE_2, ROUND_HALF_UP)
        else:
            profit_per_hour = Decimal("0.00")

        return PricingResult(
            material_cost=material_cost,
            energy_cost=energy_cost,
            depreciation_cost=depreciation_cost,
            extra_cost=extra_cost,
            unit_cost=unit_cost,
            total_cost=total_cost,
            suggested_price=suggested_price,
            minimum_price=minimum_price,
            expected_profit_unit=expected_profit_unit,
            expected_profit_total=expected_profit_total,
            expected_margin_percent=expected_margin_percent,
            profit_per_hour=profit_per_hour,
            material_details=material_details,
        )
