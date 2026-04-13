"""
Seed de dados de demonstração — 3D Factory Manager.

Execução:
    .venv\\Scripts\\python seed_data.py

Cria (idempotente via get_or_create):
    - Usuário admin
    - SystemConfig
    - Fornecedores (Supplier)
    - Impressoras (Printer)
    - Materiais + Compras históricas (MaterialPurchase → calcula average_cost_per_unit)
    - Produtos + BOM (ProductMaterial)
    - Canal de vendas
    - Ciclo completo: Simulação → Orçamento → Ordem → Produção → Venda
"""

import os
import django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'factory_manager.settings')
django.setup()

from datetime import date
from decimal import Decimal
from django.utils import timezone

from core.models import CustomUser, SystemConfig
from marketplace.models import SalesChannel, Supplier
from pricing.application import PriceSimulationService
from production.application import OrderService, ProductionService
from production.models import Material, MaterialPurchase, Printer, Product, ProductMaterial, ProductionLog
from sales.application import BudgetService, SaleService
from sales.models import Customer


def run():
    print("=" * 55)
    print("  3D Factory Manager — Seed de Dados")
    print("=" * 55)

    # ─────────────────────────────────────────
    # Usuário Admin
    # ─────────────────────────────────────────
    user, _ = CustomUser.objects.get_or_create(
        username="admin",
        defaults={"is_superuser": True, "is_staff": True}
    )
    user.set_password("admin")
    user.save()
    print("✔ Usuário admin criado/atualizado")

    # ─────────────────────────────────────────
    # SystemConfig
    # ─────────────────────────────────────────
    config = SystemConfig.objects.get_or_create_singleton()
    SystemConfig.objects.filter(pk=config.pk).update(
        failure_rate_percent=Decimal("5.00"),
        kwh_cost=Decimal("0.90"),
        monthly_operational_hours=Decimal("720.00"),
    )
    config.refresh_from_db()
    print("✔ SystemConfig configurado")

    # ─────────────────────────────────────────
    # Fornecedores (Supplier)
    # ─────────────────────────────────────────
    supplier_pla, _ = Supplier.objects.get_or_create(
        name="Polymaker Brasil",
        defaults={
            "contact_email": "vendas@polymaker.com.br",
            "phone": "(11) 3344-5566",
        }
    )
    supplier_resina, _ = Supplier.objects.get_or_create(
        name="Resiflex Distribuidora",
        defaults={
            "contact_email": "contato@resiflex.com.br",
            "phone": "(21) 98877-6655",
        }
    )
    supplier_petg, _ = Supplier.objects.get_or_create(
        name="FilaShop Nacional",
        defaults={
            "contact_email": "pedidos@filashop.com.br",
            "phone": "(51) 3210-9988",
        }
    )
    print("✔ 3 fornecedores criados/atualizados")

    # ─────────────────────────────────────────
    # Impressoras (Printer)
    # ─────────────────────────────────────────
    printer_bambu, _ = Printer.objects.get_or_create(
        name="Bambu Lab X1 Carbon",
        defaults={
            "power_watts": Decimal("350.00"),
            "acquisition_cost": Decimal("12000.00"),
            "useful_life_hours": Decimal("15000.00"),
            "is_active": True,
        }
    )
    printer_ender, _ = Printer.objects.get_or_create(
        name="Creality Ender 3 S1 Pro",
        defaults={
            "power_watts": Decimal("200.00"),
            "acquisition_cost": Decimal("3500.00"),
            "useful_life_hours": Decimal("10000.00"),
            "is_active": True,
        }
    )
    print("✔ 2 impressoras criadas/atualizadas")

    # ─────────────────────────────────────────
    # Materiais + Compras históricas
    # ─────────────────────────────────────────

    # Material 1: PLA Matte Black
    material_pla, created = Material.objects.get_or_create(
        name="PLA Matte Black",
        defaults={"base_unit": "g", "is_active": True}
    )
    if not material_pla.purchases.exists():
        # Compra antiga: R$89,90 / 1000g = R$0,0899/g
        MaterialPurchase.objects.create(
            material=material_pla,
            supplier=supplier_pla,
            invoice_number="NF-2025-001",
            total_cost=Decimal("89.90"),
            total_quantity=Decimal("1000.000"),
            purchase_date=date(2025, 10, 15),
            notes="Compra inicial de teste de fornecedor.",
        )
        # Compra recente: R$94,50 / 1000g = R$0,0945/g (custo atual)
        MaterialPurchase.objects.create(
            material=material_pla,
            supplier=supplier_pla,
            invoice_number="NF-2026-003",
            total_cost=Decimal("94.50"),
            total_quantity=Decimal("1000.000"),
            purchase_date=date(2026, 1, 20),
            notes="Reposição após promoção de início de ano.",
        )
    material_pla.refresh_from_db()
    print(f"✔ Material '{material_pla.name}' — custo médio: R${material_pla.average_cost_per_unit}/g")

    # Material 2: PETG Transparente
    material_petg, _ = Material.objects.get_or_create(
        name="PETG Transparente",
        defaults={"base_unit": "g", "is_active": True}
    )
    if not material_petg.purchases.exists():
        # Compra 1: R$110,00 / 1000g = R$0,11/g
        MaterialPurchase.objects.create(
            material=material_petg,
            supplier=supplier_petg,
            invoice_number="NF-2025-087",
            total_cost=Decimal("110.00"),
            total_quantity=Decimal("1000.000"),
            purchase_date=date(2025, 11, 5),
        )
        # Compra 2: R$162,00 / 1500g = R$0,108/g
        MaterialPurchase.objects.create(
            material=material_petg,
            supplier=supplier_petg,
            invoice_number="NF-2026-011",
            total_cost=Decimal("162.00"),
            total_quantity=Decimal("1500.000"),
            purchase_date=date(2026, 2, 10),
            notes="Compra em volume com desconto de 5%.",
        )
    material_petg.refresh_from_db()
    print(f"✔ Material '{material_petg.name}' — custo médio: R${material_petg.average_cost_per_unit}/g")

    # Material 3: Resina Standard UV
    material_resina, _ = Material.objects.get_or_create(
        name="Resina Standard UV Cinza",
        defaults={"base_unit": "ml", "is_active": True}
    )
    if not material_resina.purchases.exists():
        # Compra: R$145,00 / 500ml = R$0,29/ml
        MaterialPurchase.objects.create(
            material=material_resina,
            supplier=supplier_resina,
            invoice_number="NF-2026-009",
            total_cost=Decimal("145.00"),
            total_quantity=Decimal("500.000"),
            purchase_date=date(2026, 2, 28),
            notes="Resina para impressora SLA. Fragilidade alta no manuseio.",
        )
    material_resina.refresh_from_db()
    print(f"✔ Material '{material_resina.name}' — custo médio: R${material_resina.average_cost_per_unit}/ml")

    # ─────────────────────────────────────────
    # Produtos + BOM
    # ─────────────────────────────────────────
    product, _ = Product.objects.get_or_create(
        sku="SUP-HD-001",
        defaults={
            "name": "Suporte Headset XYZ",
            "sale_price": Decimal("85.00"),
            "estimated_print_time_hours": Decimal("3.50"),
        }
    )
    ProductMaterial.objects.get_or_create(
        product=product,
        material=material_pla,
        defaults={"quantity": Decimal("150.0000")}
    )
    print(f"✔ Produto '{product.name}' criado/atualizado")

    # ─────────────────────────────────────────
    # Canal de Vendas
    # ─────────────────────────────────────────
    channel, _ = SalesChannel.objects.get_or_create(
        name="Mercado Livre",
        defaults={
            "pricing_mode": "DIRECT",
            "fee_percent": Decimal("14.00"),
            "fixed_fee": Decimal("6.00"),
            "tax_percent": Decimal("0.00"),
            "average_shipping_cost": Decimal("0.00"),
        }
    )
    print("✔ Canal de vendas configurado")

    # ─────────────────────────────────────────
    # Ciclo completo: Sim → Orçamento → Ordem → Produção → Venda
    # ─────────────────────────────────────────
    customer, _ = Customer.objects.get_or_create(
        email="cliente.teste@ml.com",
        defaults={"name": "Cliente de Teste ML"}
    )
    now = timezone.now()

    try:
        sim = PriceSimulationService.create_simulation(
            product_id=product.pk,
            printer_id=printer_bambu.pk,
            channel_id=channel.pk,
            quantity=1,
            markup=Decimal("3.0"),
            target_margin_percent=None,
            user=user,
        )

        budget = BudgetService.create_budget_from_simulations(
            client_id=customer.pk,
            channel_id=channel.pk,
            simulation_ids=[sim.pk],
            user=user,
        )
        budget.approve()

        order = OrderService.create_from_budget(budget_id=budget.pk)
        order_item = order.items.first()

        # Tentativa com falha
        ProductionService.register_production_log(
            order_item_id=order_item.pk,
            printer_id=printer_bambu.pk,
            material_id=material_pla.pk,
            actual_print_time_hours=Decimal("1.50"),
            actual_material_used=Decimal("80.00"),
            status=ProductionLog.STATUS_FAILED,
            started_at=now,
        )

        # Produção bem-sucedida
        ProductionService.register_production_log(
            order_item_id=order_item.pk,
            printer_id=printer_bambu.pk,
            material_id=material_pla.pk,
            actual_print_time_hours=Decimal("3.80"),
            actual_material_used=Decimal("155.00"),
            status=ProductionLog.STATUS_SUCCESS,
            started_at=now,
        )

        order.finish()
        order.deliver()

        SaleService.create_sale_record(
            order_id=order.pk,
            actual_sale_price=Decimal("95.00"),
            actual_fees=Decimal("19.30"),
            sold_at=now,
            user=user,
        )
        print("✔ Ciclo completo: simulação → orçamento → ordem → produção → venda")

    except Exception as e:
        print(f"ℹ  Ciclo completo já existia ou erro ignorado: {e}")

    print("\n" + "=" * 55)
    print("  Seed finalizado com sucesso!")
    print("  Login: admin / admin")
    print("=" * 55)


if __name__ == '__main__':
    run()
