import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable, Optional

from app.clients.dto import (AlertDTO, AlertFilterDTO, AlertStatsDTO, NotificationDTO, RuleDTO, RuleStatusDTO,
                             SortDTO, StatusCountDTO)
from app.clients.interfaces import RatePolicyClient, UserServiceClient
from app.services.monitoring.models import Alert, BenchmarkSnapshot, MonitoringRule, Notification
from app.services.monitoring.repository import MonitoringRepository
from app.shared.db import ServiceDatabase
from app.shared.enums import AlertStatus, Comparison, RuleType, Severity, SortDirection, UserRole
from app.shared.errors import (ForbiddenError, NotFoundError, PreconditionError, ServiceUnavailableError,
                               ValidationError)
from app.shared.security import Actor, require_role

PCT = Decimal("0.0001")
CMP_TEXT = {Comparison.LESS_THAN: "ниже", Comparison.GREATER_THAN: "выше"}


def rule_dto(r: MonitoringRule) -> RuleDTO:
    return RuleDTO(id=r.id, name=r.name, rule_type=RuleType(r.rule_type), product_id=r.product_id,
                   comparison=Comparison(r.comparison), threshold=r.threshold,
                   severity=Severity(r.severity), is_active=r.is_active, created_by=r.created_by)


def alert_dto(a: Alert) -> AlertDTO:
    return AlertDTO(id=a.id, rule_id=a.rule_id, product_id=a.product_id, detected_value=a.detected_value,
                    threshold=a.threshold, severity=Severity(a.severity), message=a.message,
                    status=AlertStatus(a.status), detected_at=a.detected_at,
                    acknowledged_by=a.acknowledged_by, acknowledged_at=a.acknowledged_at)


def notification_dto(n: Notification) -> NotificationDTO:
    return NotificationDTO(id=n.id, recipient_id=n.recipient_id, alert_id=n.alert_id, event_type=n.event_type,
                           title=n.title, body=n.body, is_read=n.is_read, created_at=n.created_at)


def is_violated(value: Optional[Decimal], comparison: Comparison, threshold: Decimal) -> bool:
    if value is None:
        return False
    return value < threshold if comparison == Comparison.LESS_THAN else value > threshold


def _fmt(value: Decimal) -> str:
    return f"{value:.2f}".replace(".", ",")


class MonitoringService:
    def __init__(self, db: ServiceDatabase, rate_policy: RatePolicyClient, users: UserServiceClient):
        self.db = db
        self.rate_policy = rate_policy
        self.users = users

    def list_rules(self, active_only: bool = True) -> list[RuleDTO]:
        with self.db.session() as s:
            return [rule_dto(r) for r in MonitoringRepository(s).list_rules(active_only)]

    def get_rule(self, rule_id: uuid.UUID) -> RuleDTO:
        with self.db.session() as s:
            return rule_dto(self._rule(MonitoringRepository(s), rule_id))

    @staticmethod
    def _rule(repo: MonitoringRepository, rule_id: uuid.UUID) -> MonitoringRule:
        r = repo.get_rule(rule_id)
        if r is None:
            raise NotFoundError("Правило мониторинга", rule_id)
        return r

    def current_value(self, rule_id: uuid.UUID, on_date: Optional[date] = None, *,
                      strict: bool = False) -> Optional[Decimal]:
        on_date = on_date or date.today()
        with self.db.session() as s:
            r = self._rule(MonitoringRepository(s), rule_id)
            if r.rule_type == RuleType.MIN_NIM.value or r.product_id is None:
                return r.last_value
            product_id = r.product_id
        try:
            rates = self.rate_policy.get_current_rates([product_id], on_date)
        except ServiceUnavailableError:
            if strict:
                raise
            return None
        if not rates:
            return None
        with self.db.session() as s:
            snap = MonitoringRepository(s).snapshot(rates[0].benchmark_code)
            if snap is None:
                return None
            return (rates[0].rate - snap.value).quantize(PCT)

    def get_rule_status(self, rule_id: uuid.UUID) -> RuleStatusDTO:
        rule = self.get_rule(rule_id)
        value = self.current_value(rule_id)
        return RuleStatusDTO(rule_id=rule_id, current_value=value,
                             is_violated=is_violated(value, rule.comparison, rule.threshold))

    def create_rule(self, actor: Actor, name: str, rule_type: RuleType, product_id: Optional[uuid.UUID],
                    comparison: Comparison, threshold: Decimal, severity: Severity) -> RuleDTO:
        require_role(actor, UserRole.RISK_MANAGER, action="настройку правил мониторинга")
        if len((name or "").strip()) < 5:
            raise ValidationError("Наименование правила должно содержать не менее 5 символов", field="name")
        if rule_type == RuleType.SPREAD_TO_BENCHMARK:
            if product_id is None:
                raise ValidationError("Для правила спреда необходимо указать продукт", field="productId")
            if not Decimal("-20") <= threshold <= Decimal("20"):
                raise ValidationError("Порог спреда должен быть в диапазоне от −20 до 20 п. п.", field="threshold")
            self.rate_policy.get_product(product_id)
        else:
            if product_id is not None:
                raise ValidationError("Правило ЧПМ задается по банку в целом, продукт не указывается",
                                      field="productId")
            if not Decimal("0") <= threshold <= Decimal("20"):
                raise ValidationError("Порог ЧПМ должен быть в диапазоне от 0 до 20 %", field="threshold")
        with self.db.event_transaction() as s:
            repo = MonitoringRepository(s)
            if repo.same_rule(rule_type.value, product_id, comparison.value):
                raise PreconditionError("Такое правило для этого объекта уже действует")
            rule = MonitoringRule(name=name.strip(), rule_type=rule_type.value, product_id=product_id,
                                  comparison=comparison.value, threshold=threshold.quantize(PCT),
                                  severity=severity.value, is_active=True, created_by=actor.user_id,
                                  created_at=datetime.now(timezone.utc))
            repo.add(rule)
            s.flush()
            if rule_type == RuleType.SPREAD_TO_BENCHMARK:
                self.evaluate_rule(rule.id, strict=True)
            else:
                self.evaluate_rule(rule.id, self._latest_nim(), strict=True)
            return rule_dto(rule)

    def _latest_nim(self) -> Optional[Decimal]:
        with self.db.session() as s:
            values = [r.last_value for r in MonitoringRepository(s).rules_by(RuleType.MIN_NIM.value)
                      if r.last_value is not None]
            return values[0] if values else None

    def evaluate_rule(self, rule_id: uuid.UUID, value: Optional[Decimal] = None, *,
                      strict: bool = False) -> Optional[AlertDTO]:
        if value is None:
            value = self.current_value(rule_id, strict=strict)
        if value is None:
            return None
        now = datetime.now(timezone.utc)
        with self.db.session() as s:
            repo = MonitoringRepository(s)
            rule = self._rule(repo, rule_id)
            rule.last_value, rule.last_checked_at = value, now
            violated = is_violated(value, Comparison(rule.comparison), rule.threshold)
            active = repo.active_alert(rule.id)
            if not violated:
                if active is not None:
                    active.status = AlertStatus.RESOLVED.value
                return None
            if active is not None:
                return None
            unit = "%" if rule.rule_type == RuleType.MIN_NIM.value else "п. п."
            message = (f"{rule.name}: значение {_fmt(value)} {unit} "
                       f"{CMP_TEXT[Comparison(rule.comparison)]} порога {_fmt(rule.threshold)} {unit}")
            alert = Alert(rule_id=rule.id, product_id=rule.product_id, detected_value=value,
                          threshold=rule.threshold, severity=rule.severity, message=message[:500],
                          status=AlertStatus.OPEN.value, detected_at=now)
            repo.add(alert)
            s.flush()
            result = alert_dto(alert)
        recipients = self._users_with(UserRole.RISK_MANAGER, UserRole.RATE_MANAGER, strict=strict)
        self._notify(recipients, "AlertRaised", "Нарушено правило мониторинга", result.message, result.id)
        return result

    def _users_with(self, *roles: UserRole, strict: bool = False) -> list[uuid.UUID]:
        ids: list[uuid.UUID] = []
        for role in roles:
            try:
                ids += [u.id for u in self.users.list_users(role, only_active=True)]
            except ServiceUnavailableError:
                if strict:
                    raise
        return ids

    def _notify(self, recipients: Iterable[uuid.UUID], event_type: str, title: str, body: str,
                alert_id: Optional[uuid.UUID] = None) -> int:
        now = datetime.now(timezone.utc)
        with self.db.session() as s:
            repo = MonitoringRepository(s)
            count = 0
            for rid in dict.fromkeys(recipients):
                repo.add(Notification(recipient_id=rid, alert_id=alert_id, event_type=event_type,
                                      title=title[:200], body=body, is_read=False, created_at=now))
                count += 1
            return count

    def list_alerts(self, flt: AlertFilterDTO = AlertFilterDTO(), sort: Optional[SortDTO] = None) -> list[AlertDTO]:
        sort = sort or SortDTO(field="DETECTED_AT", direction=SortDirection.DESC)
        with self.db.session() as s:
            items = MonitoringRepository(s).list_alerts(
                flt.status.value if flt.status else None, flt.severity.value if flt.severity else None,
                flt.product_id, flt.detected_from, flt.detected_to, sort.field,
                sort.direction == SortDirection.DESC)
            return [alert_dto(a) for a in items]

    def alert_statistics(self) -> AlertStatsDTO:
        with self.db.session() as s:
            repo = MonitoringRepository(s)
            by_status = repo.alert_counts(Alert.status)
            by_severity = repo.alert_counts(Alert.severity)
            critical = repo.open_critical_count()
        return AlertStatsDTO(
            total=sum(by_status.values()),
            by_status=[StatusCountDTO(st.value, int(by_status.get(st.value, 0))) for st in AlertStatus],
            by_severity=[StatusCountDTO(sv.value, int(by_severity.get(sv.value, 0))) for sv in Severity],
            open_critical=int(critical))

    def get_alert(self, alert_id: uuid.UUID) -> AlertDTO:
        with self.db.session() as s:
            a = MonitoringRepository(s).get_alert(alert_id)
            if a is None:
                raise NotFoundError("Сигнал отклонения", alert_id)
            return alert_dto(a)

    def acknowledge_alert(self, actor: Actor, alert_id: uuid.UUID) -> AlertDTO:
        require_role(actor, UserRole.RISK_MANAGER, action="подтверждение сигналов")
        with self.db.session() as s:
            a = MonitoringRepository(s).get_alert(alert_id)
            if a is None:
                raise NotFoundError("Сигнал отклонения", alert_id)
            if a.status != AlertStatus.OPEN.value:
                raise PreconditionError(f"Подтвердить можно только открытый сигнал (текущий статус {a.status})")
            a.status, a.acknowledged_by = AlertStatus.ACKNOWLEDGED.value, actor.user_id
            a.acknowledged_at = datetime.now(timezone.utc)
            s.flush()
            return alert_dto(a)

    def list_notifications(self, recipient_id: uuid.UUID, unread_only: bool = False) -> list[NotificationDTO]:
        with self.db.session() as s:
            return [notification_dto(n) for n in MonitoringRepository(s).notifications(recipient_id, unread_only)]

    def mark_notification_read(self, actor: Actor, notification_id: uuid.UUID) -> NotificationDTO:
        with self.db.session() as s:
            n = MonitoringRepository(s).get_notification(notification_id)
            if n is None:
                raise NotFoundError("Уведомление", notification_id)
            if n.recipient_id != actor.user_id:
                raise ForbiddenError("Отметить уведомление может только его получатель")
            n.is_read = True
            s.flush()
            return notification_dto(n)

    def handle_indicator_value_recorded(self, code: str, value_date: date, value: Decimal) -> None:
        with self.db.session() as s:
            repo = MonitoringRepository(s)
            snap = repo.snapshot(code)
            now = datetime.now(timezone.utc)
            if snap is None:
                repo.add(BenchmarkSnapshot(indicator_code=code, value=value, value_date=value_date, updated_at=now))
            elif value_date >= snap.value_date:
                snap.value, snap.value_date, snap.updated_at = value, value_date, now

    def record_check(self, rule_id: uuid.UUID, value: Decimal, checked_at: datetime) -> None:
        with self.db.session() as s:
            r = MonitoringRepository(s).get_rule(rule_id)
            if r is not None:
                r.last_value, r.last_checked_at = value, checked_at

    def _spread_rules_for(self, product_ids=None) -> list[MonitoringRule]:
        with self.db.session() as s:
            return MonitoringRepository(s).rules_by(RuleType.SPREAD_TO_BENCHMARK.value, product_ids)

    def on_indicator_value_recorded(self, event) -> None:
        pl = event.payload
        self.handle_indicator_value_recorded(pl["indicator_code"], date.fromisoformat(pl["value_date"]),
                                             Decimal(pl["value"]))
        rules = self._spread_rules_for()
        if not rules:
            return
        products = {p.id: p for p in self.rate_policy.get_products_by_ids([r.product_id for r in rules])}
        for r in rules:
            p = products.get(r.product_id)
            if p is not None and p.benchmark_code == pl["indicator_code"]:
                self.evaluate_rule(r.id, strict=True)

    def on_product_rate_changed(self, event) -> None:
        for r in self._spread_rules_for([uuid.UUID(event.payload["product_id"])]):
            self.evaluate_rule(r.id, strict=True)

    def on_period_metrics_calculated(self, event) -> None:
        nim = Decimal(event.payload["nim"])
        with self.db.session() as s:
            rule_ids = [r.id for r in MonitoringRepository(s).rules_by(RuleType.MIN_NIM.value)]
        for rid in rule_ids:
            self.evaluate_rule(rid, nim, strict=True)

    def on_rate_proposal_submitted(self, event) -> None:
        pl = event.payload
        body = (f"{pl['product_name']}: {pl['current_rate']} % → {pl['proposed_rate']} % "
                f"с {date.fromisoformat(pl['effective_from']).strftime('%d.%m.%Y')}")
        self._notify(self._users_with(UserRole.ALCO_MEMBER, strict=True), event.event_type,
                     "Предложение направлено на КУАП", body)

    def on_rate_proposal_decided(self, event) -> None:
        pl = event.payload
        approved = pl["decision"] == "APPROVE"
        title = "Предложение утверждено КУАП" if approved else "Предложение отклонено КУАП"
        body = f"Решение по предложению {pl['proposal_id']}" + (f": {pl['comment']}" if pl.get("comment") else "")
        self._notify([uuid.UUID(pl["author_id"])], event.event_type, title, body)

    def on_impact_scenario_calculated(self, event) -> None:
        pl = event.payload
        delta = f"; изменение ЧПД {pl['nii_delta']} BYN" if pl.get("nii_delta") else ""
        self._notify([uuid.UUID(pl["author_id"])], event.event_type, "Расчет сценария завершен",
                     f"Сценарий «{pl.get('name', pl['scenario_id'])}» рассчитан{delta}")
