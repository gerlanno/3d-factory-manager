from django import template
from decimal import Decimal

register = template.Library()

@register.filter(name='currency_br')
def currency_br(value):
    """
    Formata um valor (Decimal, int, float, str) para a moeda local BRL.
    Ex: 1234.50 -> R$ 1.234,50
    """
    if value is None:
        return "R$ 0,00"
    
    try:
        # Garante que é um log numérico seguro (Decimal) antes de parse
        dec_value = Decimal(str(value))
    except (ValueError, TypeError):
        return "R$ 0,00"

    # Quantiza sempre pra duas casas
    dec_value = dec_value.quantize(Decimal("0.01"))
    
    # Formatação com separador de milhar pt-br
    formatted = f"{dec_value:,.2f}"
    formatted = formatted.replace(",", "X").replace(".", ",").replace("X", ".")
    
    return f"R$ {formatted}"
