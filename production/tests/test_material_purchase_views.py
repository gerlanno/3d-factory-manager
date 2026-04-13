"""
Testes de View — Fluxo de Compras de Material.

Cobertura mínima exigida: 85%.

Cenários testados:
    1. GET /materials/{id}/purchases/ retorna 200
    2. GET /materials/{id}/purchases/new/ retorna 200
    3. POST válido cria compra e atualiza custo do material
    4. POST com quantidade <= 0 não cria a compra (erro de validação)
    5. POST com custo negativo não cria a compra (erro de validação)
    6. Histórico ordenado da mais recente para a mais antiga
    7. Material inexistente retorna 404
"""

from datetime import date
from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from core.models import CustomUser
from production.models import Material, MaterialPurchase


def _make_material(**kwargs) -> Material:
    defaults = {"name": "PLA Test", "base_unit": "g", "is_active": True}
    defaults.update(kwargs)
    return Material.objects.create(**defaults)


def _make_purchase(material: Material, **kwargs) -> MaterialPurchase:
    p = MaterialPurchase(
        material=material,
        total_cost=kwargs.get("total_cost", Decimal("100.00")),
        total_quantity=kwargs.get("total_quantity", Decimal("1000.000")),
        purchase_date=kwargs.get("purchase_date", date.today()),
    )
    p.save()
    return p


class TestMaterialPurchasesListView(TestCase):

    def setUp(self):
        self.user = CustomUser.objects.create_user(username="viewuser", password="pass123")
        self.client = Client()
        self.client.login(username="viewuser", password="pass123")
        self.material = _make_material()

    def test_retorna_200(self):
        """GET /materials/{id}/purchases/ deve retornar HTTP 200."""
        url = reverse("production:material_purchases_list", args=[self.material.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_material_no_contexto(self):
        """O template deve receber o material correto no contexto."""
        url = reverse("production:material_purchases_list", args=[self.material.pk])
        response = self.client.get(url)
        self.assertEqual(response.context["material"], self.material)

    def test_material_inexistente_retorna_404(self):
        """Material inexistente deve retornar HTTP 404."""
        url = reverse("production:material_purchases_list", args=[99999])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_historico_ordenado_mais_recente_primeiro(self):
        """As compras devem aparecer ordenadas da mais recente para a mais antiga."""
        p1 = _make_purchase(self.material, purchase_date=date(2025, 1, 1))
        p2 = _make_purchase(self.material, purchase_date=date(2026, 2, 1))
        p3 = _make_purchase(self.material, purchase_date=date(2025, 6, 15))

        url = reverse("production:material_purchases_list", args=[self.material.pk])
        response = self.client.get(url)

        purchases = list(response.context["purchases"])
        # Mais recente deve ser p2 (2026-02-01)
        self.assertEqual(purchases[0].pk, p2.pk)

    def test_badge_latest_purchase(self):
        """O ID da compra mais recente deve estar no contexto como latest_purchase_id."""
        _make_purchase(self.material, purchase_date=date(2025, 1, 1))
        p2 = _make_purchase(self.material, purchase_date=date(2026, 3, 1))

        url = reverse("production:material_purchases_list", args=[self.material.pk])
        response = self.client.get(url)
        self.assertEqual(response.context["latest_purchase_id"], p2.pk)


class TestMaterialPurchaseCreateView(TestCase):

    def setUp(self):
        self.user = CustomUser.objects.create_user(username="viewuser2", password="pass123")
        self.client = Client()
        self.client.login(username="viewuser2", password="pass123")
        self.material = _make_material()

    def _create_url(self):
        return reverse("production:material_purchase_create", args=[self.material.pk])

    def test_get_retorna_200(self):
        """GET /materials/{id}/purchases/new/ deve retornar HTTP 200."""
        response = self.client.get(self._create_url())
        self.assertEqual(response.status_code, 200)

    def test_get_material_no_contexto(self):
        """O template deve receber o material correto no contexto."""
        response = self.client.get(self._create_url())
        self.assertEqual(response.context["material"], self.material)

    def test_material_inexistente_retorna_404(self):
        """Material inexistente deve retornar HTTP 404 no formulário."""
        url = reverse("production:material_purchase_create", args=[99999])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_post_valido_cria_compra(self):
        """POST válido deve criar MaterialPurchase e redirecionar."""
        response = self.client.post(self._create_url(), {
            "total_cost": "120.00",
            "total_quantity": "1000.000",
            "purchase_date": "2026-02-15",
            "invoice_number": "NF-TEST-001",
            "notes": "",
        })
        self.assertEqual(response.status_code, 302)  # redirect
        self.assertEqual(MaterialPurchase.objects.filter(material=self.material).count(), 1)

    def test_post_valido_atualiza_custo_material(self):
        """POST válido deve atualizar Material.average_cost_per_unit."""
        self.client.post(self._create_url(), {
            "total_cost": "50.00",
            "total_quantity": "500.000",
            "purchase_date": "2026-02-15",
        })
        self.material.refresh_from_db()
        # 50.00 / 500.000 = 0.100000
        self.assertEqual(self.material.average_cost_per_unit, Decimal("0.100000"))

    def test_post_redireciona_para_lista_de_compras(self):
        """POST válido deve redirecionar para o histórico de compras do material."""
        response = self.client.post(self._create_url(), {
            "total_cost": "100.00",
            "total_quantity": "1000.000",
            "purchase_date": "2026-02-15",
        })
        expected_url = reverse("production:material_purchases_list", args=[self.material.pk])
        self.assertRedirects(response, expected_url)

    def test_quantidade_zero_nao_cria_compra(self):
        """POST com quantidade = 0 não deve criar compra."""
        response = self.client.post(self._create_url(), {
            "total_cost": "100.00",
            "total_quantity": "0",
            "purchase_date": "2026-02-15",
        })
        # Deve renderizar novamente o form (200) ou redirecionar sem criar
        self.assertEqual(MaterialPurchase.objects.filter(material=self.material).count(), 0)

    def test_quantidade_negativa_nao_cria_compra(self):
        """POST com quantidade negativa não deve criar compra."""
        self.client.post(self._create_url(), {
            "total_cost": "100.00",
            "total_quantity": "-500",
            "purchase_date": "2026-02-15",
        })
        self.assertEqual(MaterialPurchase.objects.filter(material=self.material).count(), 0)

    def test_custo_negativo_nao_cria_compra(self):
        """POST com custo total negativo não deve criar compra."""
        self.client.post(self._create_url(), {
            "total_cost": "-10.00",
            "total_quantity": "1000.000",
            "purchase_date": "2026-02-15",
        })
        self.assertEqual(MaterialPurchase.objects.filter(material=self.material).count(), 0)

    def test_preview_cost_no_contexto_pos_erro(self):
        """Após erro de validação, preview_cost deve ser calculado e passado ao template."""
        # Enviar custo que calcula para 0.100000
        response = self.client.post(self._create_url(), {
            "total_cost": "100.00",
            "total_quantity": "1000.000",
            "purchase_date": "",  # inválido — forçar re-render
        })
        self.assertEqual(response.status_code, 200)
        # preview_cost deve estar no contexto
        self.assertIn("preview_cost", response.context)
