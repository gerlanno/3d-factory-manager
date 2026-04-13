"""
Testes para as Views de Produto e BOM (Bill of Materials).

Garante que o CRUD de Produtos funciona corretamente e que o 
ProductMaterialFormSet (inline) salva, valida e persiste os materiais.
"""

from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.models import CustomUser
from production.models import Material, Product, ProductMaterial


class ProductViewsTest(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(username="testuser", password="123")
        self.client.login(username="testuser", password="123")

        # Material base para usar na BOM
        self.material1 = Material.objects.create(
            name="PLA Red", base_unit="g", average_cost_per_unit=Decimal("0.10"), stock_quantity=Decimal("1000")
        )
        self.material2 = Material.objects.create(
            name="PETG Clear", base_unit="g", average_cost_per_unit=Decimal("0.15"), stock_quantity=Decimal("1000")
        )

        # Produto existente
        self.product = Product.objects.create(
            name="Produto Teste 1",
            sku="PT-001",
            sale_price=Decimal("150.00"),
            estimated_print_time_hours=Decimal("2.50"),
        )
        ProductMaterial.objects.create(product=self.product, material=self.material1, quantity=Decimal("150"))

    def test_product_list_view(self):
        """A listagem deve exibir o produto e seu SKU."""
        response = self.client.get(reverse('production:product_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Produto Teste 1")
        self.assertContains(response, "PT-001")

    def test_product_create_view_get(self):
        """A tela de novo produto deve carregar com os forms e o formset vazio."""
        response = self.client.get(reverse('production:product_create'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Novo Produto")
        self.assertContains(response, "materials-TOTAL_FORMS")

    def test_product_create_with_bom(self):
        """Deve criar um Produto e sua BOM (ProductMaterial) atomicamente."""
        data = {
            # Dados principais do Produto
            'name': 'Produto Novo',
            'sku': 'PN-002',
            'sale_price': '200.00',
            'estimated_print_time_hours': '3.00',
            'description': 'Novo com BOM',
            
            # Formset Management Data
            'materials-TOTAL_FORMS': '2',
            'materials-INITIAL_FORMS': '0',
            'materials-MIN_NUM_FORMS': '1',
            'materials-MAX_NUM_FORMS': '1000',

            # Linha 1 da BOM
            'materials-0-product': '',
            'materials-0-material': str(self.material1.id),
            'materials-0-quantity': '100.00',
            
            # Linha 2 da BOM
            'materials-1-product': '',
            'materials-1-material': str(self.material2.id),
            'materials-1-quantity': '50.00',
        }

        response = self.client.post(reverse('production:product_create'), data=data)
        
        if response.status_code == 200:
            print("MAIN FORM ERRORS:", response.context['form'].errors)
            print("BOM FORMSET ERRORS:", response.context['materials_formset'].errors)
            print("BOM NON-FORM ERRORS:", response.context['materials_formset'].non_form_errors())

        # Redireciona para a lista em caso de sucesso
        self.assertRedirects(response, reverse('production:product_list'))

        # Verifica Produto criado
        novo_produto = Product.objects.get(sku='PN-002')
        self.assertEqual(novo_produto.name, 'Produto Novo')
        self.assertEqual(novo_produto.sale_price, Decimal('200.00'))

        # Verifica BOM associada
        materiais = novo_produto.materials.all()
        self.assertEqual(materiais.count(), 2)
        
        mat1 = materiais.get(material=self.material1)
        self.assertEqual(mat1.quantity, Decimal('100.00'))
        
        mat2 = materiais.get(material=self.material2)
        self.assertEqual(mat2.quantity, Decimal('50.00'))

    def test_product_update_bom(self):
        """Deve atualizar o Produto e permitir exclusão de linha da BOM."""
        # Pega a BOM existente do setup
        bom_existente = self.product.materials.first()

        data = {
            'name': 'Produto Atualizado',
            'sku': 'PT-001',
            'sale_price': '160.00',
            'estimated_print_time_hours': '2.50',
            
            # Formset Management Data
            'materials-TOTAL_FORMS': '1',
            'materials-INITIAL_FORMS': '1',
            'materials-MIN_NUM_FORMS': '1',
            'materials-MAX_NUM_FORMS': '1000',
            
            # Modificando a BOM existente
            'materials-0-id': str(bom_existente.id),
            'materials-0-product': str(self.product.id),
            'materials-0-material': str(self.material2.id), # troca de PLA para PETG
            'materials-0-quantity': '200.00', # altera qtde
        }

        response = self.client.post(reverse('production:product_edit', args=[self.product.id]), data=data)
        self.assertRedirects(response, reverse('production:product_list'))

        self.product.refresh_from_db()
        self.assertEqual(self.product.name, 'Produto Atualizado')
        self.assertEqual(self.product.sale_price, Decimal('160.00'))

        # Verifica se BOM mudou de material1 (PLA) para material2 (PETG)
        self.assertEqual(self.product.materials.count(), 1)
        bom_atualizada = self.product.materials.first()
        self.assertEqual(bom_atualizada.material.id, self.material2.id)
        self.assertEqual(bom_atualizada.quantity, Decimal('200.00'))

    def test_product_delete(self):
        """Deve excluir um Produto (que exclui via Cascade/Protect conforme models)."""
        # Exibição do modal não tem view própria, apenas o POST delete
        response = self.client.post(reverse('production:product_delete', args=[self.product.id]))
        self.assertRedirects(response, reverse('production:product_list'))
        
        # Produto sumiu do banco
        self.assertFalse(Product.objects.filter(id=self.product.id).exists())
        # ProductMaterial associado sumiu (pois modelo tem Cascade ou limpa no app)
        self.assertFalse(ProductMaterial.objects.filter(product_id=self.product.id).exists())
