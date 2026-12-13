"""Bindings between the existing Python interfaces and the public gRPC services."""

from dataclasses import fields
from inspect import signature

from app.clients import stubs
from google.protobuf.message_factory import GetMessageClass

from app.clients.protobuf import decode_model, encode_model, hints, read, unwrap_optional, write
from app.clients.proto import (
    financial_metrics_pb2, financial_metrics_pb2_grpc,
    impact_analysis_pb2, impact_analysis_pb2_grpc,
    market_data_pb2, market_data_pb2_grpc,
    monitoring_pb2, monitoring_pb2_grpc,
    rate_policy_pb2, rate_policy_pb2_grpc,
)
from app.services.financial_metrics.service import FactInput


class ServiceContract:
    def __init__(self, interface, messages, grpc, definitions):
        service, = messages.DESCRIPTOR.services_by_name.values()
        self.interface = interface
        self.grpc = grpc
        self.service = service.name
        self.methods = {}
        for definition in definitions:
            method, request_fields, *options = definition
            rpc_name = options[0] if options else "".join(x.title() for x in method.split("_"))
            result_field = options[1] if len(options) == 2 else None
            self.methods[method] = Rpc(getattr(interface, method), service.methods_by_name[rpc_name],
                                       request_fields.split(), result_field)
        if {rpc.name for rpc in self.methods.values()} != set(service.methods_by_name):
            raise ValueError(f"Incomplete bindings for {service.full_name}")


class Rpc:
    def __init__(self, method, descriptor, request_fields, result_field):
        self.name = descriptor.name
        self.request = GetMessageClass(descriptor.input_type)
        self.response = GetMessageClass(descriptor.output_type)
        self.result_field = result_field
        self.inputs = [(path, hints(method)[argument])
                       for path, argument in zip(request_fields, list(signature(method).parameters)[1:],
                                                 strict=True)]
        self.result = hints(method)["return"]

    @staticmethod
    def _target(message, path):
        parent, dot, name = path.partition(".")
        return (getattr(message, parent), name) if dot else (message, parent)

    def make_request(self, args):
        request = self.request()
        for (path, _), value in zip(self.inputs, args, strict=True):
            if path == "*":
                for field in fields(value):
                    name = "only_active" if field.name == "active_only" else field.name
                    write(request, name, getattr(value, field.name))
            else:
                target, name = self._target(request, path)
                write(target, name, value)
                if self.name in ("GetPeriodFacts", "ListProducts") and name in ("product_ids", "ids"):
                    request.filter_product_ids = value is not None
        return request

    def parse_request(self, request):
        arguments = []
        for path, kind in self.inputs:
            if path == "*":
                value = kind(**{
                    field.name: read(request, "only_active" if field.name == "active_only" else field.name,
                                     hints(kind)[field.name])
                    for field in fields(kind)
                })
            else:
                target, name = self._target(request, path)
                if self.name in ("GetPeriodFacts", "ListProducts") and name in ("product_ids", "ids"):
                    value = (read(target, name, unwrap_optional(kind)[0])
                             if request.filter_product_ids or getattr(request, name) else None)
                elif self.name == "LoadPeriodFacts" and name == "facts":
                    value = read(target, name, list[FactInput])
                else:
                    value = read(target, name, kind)
            arguments.append(value)
        return arguments

    def make_response(self, result):
        response = self.response()
        if self.result_field:
            write(response, self.result_field, result)
        elif result is not None:
            encode_model(response, result)
        return response

    def parse_response(self, response):
        if self.result_field:
            return read(response, self.result_field, self.result)
        kind, optional = unwrap_optional(self.result)
        if optional and not response.ListFields():
            return None
        return decode_model(response, kind)


CONTRACTS = {
    "market_data": ServiceContract(stubs.MarketDataStub, market_data_pb2, market_data_pb2_grpc, [
        ("list_indicators", "", "ListIndicators", "indicators"),
        ("get_indicator", "code"),
        ("get_latest_value", "indicator_code on_date"),
        ("list_values", "indicator_code date_from date_to", "ListValues", "values"),
        ("get_statistics", "indicator_code date_from date_to"),
        ("record_value", "actor indicator_code value_date value"),
    ]),
    "rate_policy": ServiceContract(stubs.RatePolicyStub, rate_policy_pb2, rate_policy_pb2_grpc, [
        ("list_products", "* sort on_date ids", "ListProducts", "products"),
        ("get_product", "id"),
        ("get_products_by_ids", "ids", "GetProductsByIds", "products"),
        ("get_current_rates", "product_ids on_date", "GetCurrentRates", "rates"),
        ("get_current_rate", "product_id on_date"),
        ("get_rate_history", "product_id date_from date_to", "GetRateHistory", "versions"),
        ("get_spread_to_benchmark", "product_id on_date", "GetSpreadToBenchmark", "spread"),
        ("get_rate_overview", "on_date", "GetRateOverview", "items"),
        ("list_proposals", "* sort viewer", "ListProposals", "proposals"),
        ("proposal_statistics", "* viewer", "GetProposalStatistics"),
        ("get_proposal", "id viewer"),
        ("list_decisions", "id", "ListDecisions", "decisions"),
        ("create_proposal", "actor product_id proposed_rate effective_from justification"),
        ("revise_proposal", "actor proposal_id proposed_rate effective_from justification"),
        ("submit_proposal", "actor proposal_id"),
        ("decide_proposal", "actor proposal_id decision comment"),
    ]),
    "financial_metrics": ServiceContract(stubs.FinancialMetricsStub, financial_metrics_pb2, financial_metrics_pb2_grpc, [
        ("list_periods", "", "ListPeriods", "periods"),
        ("get_period", "id"),
        ("get_latest_closed_period", ""),
        ("get_period_facts", "period_id product_ids product_type sort", "GetPeriodFacts", "facts"),
        ("get_bank_metrics", "period_id"),
        ("portfolio_summary", "id", "GetPortfolioSummary"),
        ("metrics_trend", "date_from date_to", "GetMetricsTrend", "points"),
        ("load_period_facts", "actor period_label period_start period_end facts"),
        ("close_period", "actor period_id"),
    ]),
    "impact_analysis": ServiceContract(stubs.ImpactAnalysisStub, impact_analysis_pb2, impact_analysis_pb2_grpc, [
        ("list_scenarios", "* sort", "ListScenarios", "scenarios"),
        ("get_scenario", "id"),
        ("get_scenario_summary", "id"),
        ("list_rate_changes", "id", "ListRateChanges", "changes"),
        ("list_results", "scenario_id product_id", "ListResults", "results"),
        ("preview", "base_period_id horizon_months changes"),
        ("run_forecast", "actor name base_period_id horizon_months changes proposal_id"),
        ("run_retrospective", "actor name product_id period_before_id period_after_id"),
    ]),
    "monitoring": ServiceContract(stubs.MonitoringStub, monitoring_pb2, monitoring_pb2_grpc, [
        ("list_rules", "active_only", "ListRules", "rules"),
        ("get_rule", "rule_id"),
        ("get_rule_status", "rule_id"),
        ("list_alerts", "* sort", "ListAlerts", "alerts"),
        ("alert_statistics", "", "GetAlertStatistics"),
        ("get_alert", "alert_id"),
        ("list_notifications", "recipient_id unread_only", "ListNotifications", "notifications"),
        ("create_rule", "actor rule.name rule.rule_type rule.product_id rule.comparison rule.threshold rule.severity"),
        ("acknowledge_alert", "actor alert_id"),
        ("mark_notification_read", "actor notification_id", "MarkNotificationRead"),
    ]),
}
