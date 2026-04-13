from os import access
from django.test import TestCase
from django.urls import reverse

from core.models import CustomUser

class TestDashboardView(TestCase):

    def setUp(self):
        self.user = CustomUser.objects.create_user(username="admin", password="password")
        self.url = reverse("reports:dashboard")

    def test_redirect_unauthenticated_user(self):
        """Usuário anônimo bate no muro do LoginRequiredMixin"""
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("/accounts/login/"))

    def test_dashboard_renders_for_authenticated_user(self):
        """Usuário com login válido recebe o 200 e o context estrutural."""
        self.client.login(username="admin", password="password")
        response = self.client.get(self.url)
        
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "reports/dashboard.html")
        
        # Testando presença no context dict
        self.assertIn("total_profit", response.context)
        self.assertIn("profit_by_channel", response.context)
        self.assertIn("profit_by_product", response.context)
        self.assertIn("roi_by_printer", response.context)
        self.assertIn("margin_analysis", response.context)
        self.assertIn("failure_rate", response.context)
        self.assertIn("capacity", response.context)
        self.assertIn("start_date", response.context)
        self.assertIn("end_date", response.context)

    def test_dashboard_filters_date_in_get(self):
        """Passar start_date e end_date aciona validação normal na view (e envia ao KPIService)."""
        self.client.login(username="admin", password="password")
        response = self.client.get(self.url, {"start_date": "2024-01-01", "end_date": "2024-12-31"})
        
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["start_date"], "2024-01-01")
        self.assertEqual(response.context["end_date"], "2024-12-31")

    def test_dashboard_invalid_format_ignores_quietly(self):
        """Um input date aleatório ou corrompido é limpado e continua renderizando o layout."""
        self.client.login(username="admin", password="password")
        response = self.client.get(self.url, {"start_date": "2024/01/01"})
        
        self.assertEqual(response.status_code, 200)
        # O parse datetime nativo da view intercepta o value error. Mostra no input, mas internamente usa None no Service.
        self.assertEqual(response.context["start_date"], "2024/01/01")
