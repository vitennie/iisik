import uuid
from typing import Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.services.monitoring.models import Alert, BenchmarkSnapshot, MonitoringRule, Notification


class MonitoringRepository:
    def __init__(self, session: Session):
        self.s = session

    def list_rules(self, active_only: bool = True) -> list[MonitoringRule]:
        q = select(MonitoringRule).order_by(MonitoringRule.created_at)
        if active_only:
            q = q.where(MonitoringRule.is_active.is_(True))
        return list(self.s.scalars(q))

    def get_rule(self, rule_id: uuid.UUID) -> Optional[MonitoringRule]:
        return self.s.get(MonitoringRule, rule_id)

    def list_alerts(self, status: Optional[str] = None, severity: Optional[str] = None,
                    product_id: Optional[uuid.UUID] = None, detected_from=None, detected_to=None,
                    sort_field: str = "DETECTED_AT", sort_desc: bool = True) -> list[Alert]:
        q = select(Alert)
        if status:
            q = q.where(Alert.status == status)
        if severity:
            q = q.where(Alert.severity == severity)
        if product_id:
            q = q.where(Alert.product_id == product_id)
        if detected_from:
            q = q.where(func.date(Alert.detected_at) >= detected_from)
        if detected_to:
            q = q.where(func.date(Alert.detected_at) <= detected_to)
        if sort_field == "SEVERITY":
            rank = case((Alert.severity == "CRITICAL", 3), (Alert.severity == "WARNING", 2), else_=1)
            q = q.order_by(rank.desc() if sort_desc else rank.asc(), Alert.detected_at.desc())
        else:
            q = q.order_by(Alert.detected_at.desc() if sort_desc else Alert.detected_at.asc())
        return list(self.s.scalars(q))

    def alert_counts(self, column):
        return dict(self.s.execute(select(column, func.count(Alert.id)).group_by(column)).all())

    def open_critical_count(self) -> int:
        return self.s.scalar(select(func.count(Alert.id)).where(Alert.status != "RESOLVED",
                                                                Alert.severity == "CRITICAL")) or 0

    def active_alert(self, rule_id: uuid.UUID) -> Optional[Alert]:
        q = select(Alert).where(Alert.rule_id == rule_id, Alert.status.in_(["OPEN", "ACKNOWLEDGED"]))
        return self.s.scalar(q.limit(1))

    def rules_by(self, rule_type: str, product_ids=None) -> list[MonitoringRule]:
        q = select(MonitoringRule).where(MonitoringRule.is_active.is_(True), MonitoringRule.rule_type == rule_type)
        if product_ids is not None:
            q = q.where(MonitoringRule.product_id.in_(list(product_ids)))
        return list(self.s.scalars(q))

    def same_rule(self, rule_type: str, product_id, comparison: str) -> Optional[MonitoringRule]:
        q = select(MonitoringRule).where(MonitoringRule.is_active.is_(True), MonitoringRule.rule_type == rule_type,
                                         MonitoringRule.comparison == comparison)
        q = q.where(MonitoringRule.product_id.is_(None) if product_id is None
                    else MonitoringRule.product_id == product_id)
        return self.s.scalar(q.limit(1))

    def get_notification(self, notification_id: uuid.UUID) -> Optional[Notification]:
        return self.s.get(Notification, notification_id)

    def get_alert(self, alert_id: uuid.UUID) -> Optional[Alert]:
        return self.s.get(Alert, alert_id)

    def notifications(self, recipient_id: uuid.UUID, unread_only: bool = False) -> list[Notification]:
        q = select(Notification).where(Notification.recipient_id == recipient_id)
        if unread_only:
            q = q.where(Notification.is_read.is_(False))
        return list(self.s.scalars(q.order_by(Notification.created_at.desc())))

    def snapshot(self, code: str) -> Optional[BenchmarkSnapshot]:
        return self.s.get(BenchmarkSnapshot, code)

    def add(self, obj) -> None:
        self.s.add(obj)
