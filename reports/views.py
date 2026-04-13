from django.contrib.auth.mixins import LoginRequiredMixin
from django.views import View
from django.shortcuts import render
from datetime import datetime
from .application import KPIService

class DashboardView(LoginRequiredMixin, View):
    """
    Exibe o MVP Visual Executivo extraindo dados read-only do KPIService.
    """

    def get(self, request):
        start_date_str = request.GET.get("start_date")
        end_date_str = request.GET.get("end_date")

        start_date = None
        end_date = None

        # Converter texto de formulário HTML (YYYY-MM-DD)
        if start_date_str:
            try:
                start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
            except ValueError:
                pass
        if end_date_str:
            try:
                end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date()
            except ValueError:
                pass

        import json
        
        # Recupera as informações estritas
        raw_profit_channel = KPIService.get_profit_by_channel(start_date, end_date)
        raw_profit_product = KPIService.get_profit_by_product(start_date, end_date)
        
        # Prepara dados do Gráfico de Canal (Top Canais - Chart.js Pie)
        channel_chart_data = {
            "labels": [c["channel_name"] for c in raw_profit_channel],
            "data": [float(c["total_revenue"]) for c in raw_profit_channel] # Float seguro apenas pro Chart JS
        }
        
        # Prepara dados do Top 5 Produtos (Chart.js Bar - Stacked)
        top5_products = raw_profit_product[:5]
        product_chart_data = {
            "labels": [p["product_name"] for p in top5_products],
            "revenue": [float(p["total_revenue"]) for p in top5_products],
            "profit": [float(p["total_profit"]) for p in top5_products]
        }
        
        context = {
            "total_profit": KPIService.get_total_profit(start_date, end_date),
            "profit_by_channel": raw_profit_channel,
            "profit_by_product": raw_profit_product,
            "roi_by_printer": KPIService.get_roi_by_printer(),  # ROI é atemporal contábil global
            "margin_analysis": KPIService.get_margin_analysis(start_date, end_date),
            "failure_rate": KPIService.get_failure_rate(start_date, end_date),
            "capacity": KPIService.get_capacity_usage(start_date, end_date),
            "start_date": start_date_str or "",
            "end_date": end_date_str or "",
            # Payloads para JS
            "channel_chart_data": json.dumps(channel_chart_data),
            "product_chart_data": json.dumps(product_chart_data)
        }

        return render(request, "reports/dashboard.html", context)
