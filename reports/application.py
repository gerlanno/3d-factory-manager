"""
Camada de aplicação — KPIService.

Responsável por compilar as métricas e relatórios financeiros/operacionais
da fábrica em tempo real (read-only), sem recalcular snapshots ou afetar
o desempenho de operações normais. Todas as métricas dependem do fim da cadeia,
(SaleRecord e ProductionLogs) garantindo integridade e realidade executiva.
"""

from decimal import Decimal

from django.db.models import Avg, Count, F, Q, Sum

from core.models import SystemConfig
from pricing.models import PriceSimulation
from production.models import OrderItem, Printer, ProductionLog
from sales.models import SaleRecord


class KPIService:
    """
    Serviço analítico (Reports). Ler, agrupar e projetar KPIs.
    As operações são puramente matemáticas sobre dados fechados.
    Nenhuma transação atômica é exigida para leitura, mas a exatidão Decimal
    é sempre preservada.
    """

    @staticmethod
    def _apply_date_filter(qs, date_field, start_date=None, end_date=None):
        """Aplica filtros de data a um queryset, se fornecidos."""
        if start_date:
            qs = qs.filter(**{f"{date_field}__gte": start_date})
        if end_date:
            qs = qs.filter(**{f"{date_field}__lte": end_date})
        return qs

    @staticmethod
    def get_total_profit(start_date=None, end_date=None) -> Decimal:
        """Soma o lucro real depositado na base."""
        qs = SaleRecord.objects.all()
        qs = KPIService._apply_date_filter(qs, "sold_at", start_date, end_date)
        
        agg = qs.aggregate(total=Sum("actual_profit"))
        return Decimal(str(agg["total"])) if agg["total"] is not None else Decimal("0.00")

    @staticmethod
    def get_profit_by_channel(start_date=None, end_date=None) -> list[dict]:
        """Agraga lucro fechado, receita e custo por canal de venda."""
        qs = SaleRecord.objects.select_related("channel").all()
        qs = KPIService._apply_date_filter(qs, "sold_at", start_date, end_date)

        results = (
            qs.values("channel_id", "channel__name")
            .annotate(
                total_profit=Sum("actual_profit"),
                total_revenue=Sum("actual_sale_price"),
                total_cost=Sum("production_total_cost_snapshot"),
            )
            .order_by("-total_profit")
        )

        return [
            {
                "channel_id": row["channel_id"],
                "channel_name": row["channel__name"],
                "total_profit": Decimal(str(row["total_profit"])).quantize(Decimal("0.01")),
                "total_revenue": Decimal(str(row["total_revenue"])).quantize(Decimal("0.01")),
                "total_cost": Decimal(str(row["total_cost"])).quantize(Decimal("0.01")),
            }
            for row in results
        ]

    @staticmethod
    def get_profit_by_product(start_date=None, end_date=None) -> list[dict]:
        """
        Calcula rentabilidade por produto rateada proporcionalmente à
        receita do produto dentro da Order consolidada final.
        """
        # Obter todas as Orders vendidas no período
        qs_sales = SaleRecord.objects.select_related("order").all()
        qs_sales = KPIService._apply_date_filter(qs_sales, "sold_at", start_date, end_date)
        
        # Para evitar N+1 massivos, calculamos offline a proporção via python (eficiente para analytics)
        # 1. Recuperar info das sales
        sales_info = {
            s.order_id: {
                "profit": s.actual_profit,
                "revenue": s.actual_sale_price,
            }
            for s in qs_sales
        }

        if not sales_info:
            return []

        # 2. Resgatar os itens dessas ordens
        order_ids = list(sales_info.keys())
        items = (
            OrderItem.objects.filter(order_id__in=order_ids)
            .select_related("product", "budget_item")
            .all()
        )

        # 3. Agrupar por order_id as proporções originais
        # soma das receitas esperadas originally na Order
        order_expected_total = {}
        for item in items:
            oid = item.order_id
            order_expected_total.setdefault(oid, Decimal("0.00"))
            order_expected_total[oid] += item.budget_item.total_price_snapshot

        # 4. Acumular lucro ponderado no Product
        product_metrics = {}

        for item in items:
            oid = item.order_id
            pid = item.product_id
            p_name = item.product.name

            # Proporção deste item na receita "teórica" original
            item_expected_revenue = item.budget_item.total_price_snapshot
            order_total_exp = order_expected_total.get(oid, Decimal("0.00"))

            if order_total_exp > Decimal("0"):
                proportion = item_expected_revenue / order_total_exp
            else:
                proportion = Decimal("0.00")

            # Rateia o lucro e a receita real da SaleRecord baseada nessa proporção
            s_info = sales_info[oid]
            item_real_profit = s_info["profit"] * proportion
            item_real_revenue = s_info["revenue"] * proportion

            if pid not in product_metrics:
                product_metrics[pid] = {
                    "product_id": pid,
                    "product_name": p_name,
                    "total_profit": Decimal("0.00"),
                    "total_revenue": Decimal("0.00"),
                }
            
            product_metrics[pid]["total_profit"] += item_real_profit
            product_metrics[pid]["total_revenue"] += item_real_revenue

        # 5. Converter pra dec quantizado em lista
        final_list = []
        for v in product_metrics.values():
            v["total_profit"] = v["total_profit"].quantize(Decimal("0.01"))
            v["total_revenue"] = v["total_revenue"].quantize(Decimal("0.01"))
            final_list.append(v)
        
        final_list.sort(key=lambda x: x["total_profit"], reverse=True)
        return final_list

    @staticmethod
    def get_roi_by_printer() -> list[dict]:
        """Calcula o ROI (Return on Investment) por impressora."""
        # 1. Mapea lucratividade de transações finais
        # Se uma impressora participou de uma OrderItem finalizada e vendida, ela agrega esse lucro para si?
        # A regra define: "lucro_associado = soma actual_profit das Orders que usaram a impressora"
        # Como o lucro é do conjunto, a métrica isola: se participou ativamente (logs validos) numa transição final de Order.

        # Para cada printer:
        printers = Printer.objects.all()
        results = []

        # Precisamos somar o "actual_profit" apenas de Orders que TIVERAM participação dessa printer
        for printer in printers:
            # Pegamos todas as Orders únicas que tiveram log produtivo SUCCESS ou REPRINT nesta impressora
            valid_orders_ids = ProductionLog.objects.filter(
                printer=printer,
                status__in=[ProductionLog.STATUS_SUCCESS, ProductionLog.STATUS_REPRINT]
            ).values_list("order_id", flat=True).distinct()

            # Pega as SaleRecords dessas orders
            total_profit_agg = SaleRecord.objects.filter(
                order_id__in=valid_orders_ids
            ).aggregate(total=Sum("actual_profit"))

            total_profit = Decimal(str(total_profit_agg["total"])) if total_profit_agg["total"] else Decimal("0.00")
            acq_cost = printer.acquisition_cost

            if acq_cost > Decimal("0"):
                roi = total_profit / acq_cost
            else:
                roi = Decimal("0.00")

            results.append({
                "printer_id": printer.pk,
                "printer_name": printer.name,
                "roi": roi.quantize(Decimal("0.01")),
                "total_profit": total_profit.quantize(Decimal("0.01")),
            })
        
        results.sort(key=lambda x: x["roi"], reverse=True)
        return results

    @staticmethod
    def get_margin_analysis(start_date=None, end_date=None) -> dict:
        """
        Cruza as margens de simulação planejadas com a dura realidade do chão de fábrica (SaleRecord).
        """
        # Para isso pegamos orçamentos fechados (SaleRecord tem via de Order->Budget)
        # Pega as vendas
        qs = SaleRecord.objects.select_related("order__budget").all()
        qs = KPIService._apply_date_filter(qs, "sold_at", start_date, end_date)

        total_real_margin = Decimal("0.00")
        total_expected_margin = Decimal("0.00")
        count = Decimal("0")

        # Devido a itens com margens diferentes e agregados de Order, calculamos 1 a 1 de forma ponderada
        for sale in qs:
            revenue = sale.actual_sale_price
            if revenue > Decimal("0"):
                real_margin = (sale.actual_profit / revenue) * Decimal("100")
            else:
                real_margin = Decimal("0.00")
            
            # Margem média prevista deste budget (agrupando itens do budget)
            b_items = sale.order.budget.items.all()
            b_exp_profits = sum(bi.expected_profit_unit_snapshot * bi.quantity for bi in b_items)
            b_exp_revenues = sum(bi.total_price_snapshot for bi in b_items)

            if b_exp_revenues > Decimal("0"):
                expected_margin = (b_exp_profits / b_exp_revenues) * Decimal("100")
            else:
                expected_margin = Decimal("0.00")

            total_real_margin += real_margin
            total_expected_margin += expected_margin
            count += Decimal("1")
        
        if count > Decimal("0"):
            avg_real = total_real_margin / count
            avg_expected = total_expected_margin / count
        else:
            avg_real = Decimal("0.00")
            avg_expected = Decimal("0.00")
        
        diff = avg_real - avg_expected

        return {
            "average_expected_margin": avg_expected.quantize(Decimal("0.01")),
            "average_real_margin": avg_real.quantize(Decimal("0.01")),
            "difference_percent": diff.quantize(Decimal("0.01")),
        }

    @staticmethod
    def get_failure_rate(start_date=None, end_date=None) -> Decimal:
        """Taxa efetiva do chão de fábrica (peças refugadas)."""
        qs = ProductionLog.objects.all()
        qs = KPIService._apply_date_filter(qs, "created_at", start_date, end_date)

        agg = qs.aggregate(
            total=Count("id"),
            failed=Count("id", filter=Q(status=ProductionLog.STATUS_FAILED))
        )

        total = Decimal(str(agg["total"]))
        failed = Decimal(str(agg["failed"]))

        if total > Decimal("0"):
            rate = (failed / total) * Decimal("100")
            return rate.quantize(Decimal("0.01"))
        return Decimal("0.00")

    @staticmethod
    def get_capacity_usage(start_date=None, end_date=None) -> dict:
        """Horas usadas vs Capacidade Global da Planta"""
        config = SystemConfig.objects.get_or_create_singleton()
        hours_available = Decimal(str(config.monthly_operational_hours))

        # Todo log de produção tomou tempo real (seja SUCCESS, FAILED ou REPRINT)
        qs = ProductionLog.objects.all()
        qs = KPIService._apply_date_filter(qs, "created_at", start_date, end_date)

        agg = qs.aggregate(used=Sum("actual_print_time_hours"))
        hours_used = Decimal(str(agg["used"])) if agg["used"] is not None else Decimal("0.00")

        if hours_available > Decimal("0"):
            percent = (hours_used / hours_available) * Decimal("100")
        else:
            percent = Decimal("0.00")
        
        return {
            "hours_used": hours_used.quantize(Decimal("0.01")),
            "hours_available": hours_available.quantize(Decimal("0.01")),
            "usage_percent": percent.quantize(Decimal("0.01")),
        }
