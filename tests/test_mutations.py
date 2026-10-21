from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.clients.dto import AlertFilterDTO, RateChangeDTO
from app.services.rate_policy.seed import pid, prop_id
from app.shared.ids import user_id as uid
from app.shared.enums import AlertStatus, DecisionType, ProposalStatus, RuleType, Comparison, Severity, \
    ScenarioStatus, UserRole
from app.shared.errors import ForbiddenError, PreconditionError, ValidationError
from app.shared.ids import stable_id
from app.shared.security import Actor

MANAGER = Actor(uid("rate_manager"), UserRole.RATE_MANAGER, "Мельник О. В.")
ANALYST = Actor(uid("analyst"), UserRole.ANALYST, "Савицкий Д. О.")
CHAIR = Actor(uid("alco_chair"), UserRole.ALCO_MEMBER, "Жукова И. Н.")
RISK = Actor(uid("risk_manager"), UserRole.RISK_MANAGER, "Лис Н. А.")
AUG = stable_id("period:2026-08")
SEP = stable_id("period:2026-09")
LATER = date.today() + timedelta(days=45)
WHY = "Снижение ставки вслед за рынком и снижение процентных расходов банка"


def _new_proposal(c, code="DEP_RET_BYN_6M", rate="10.500"):
    return c.rate_policy_client.create_proposal(MANAGER, pid(code), D(rate), LATER, WHY)


def test_full_proposal_lifecycle(fresh):
    c = fresh
    p = _new_proposal(c)
    assert p.status == ProposalStatus.DRAFT and p.current_rate == D("11.000")
    with pytest.raises(PreconditionError):
        c.rate_policy_client.submit_proposal(MANAGER, p.id)
    sc = c.analysis_client.run_forecast(MANAGER, "Сценарий для предложения", AUG, 12,
                                        [RateChangeDTO(pid("DEP_RET_BYN_6M"), D("10.5"), D("-1"))], p.id)
    p = c.rate_policy_client.get_proposal(p.id)
    assert p.impact_scenario_id == sc.id and p.impact_nii_delta > 0
    p = c.rate_policy_client.submit_proposal(MANAGER, p.id)
    assert p.status == ProposalStatus.SUBMITTED
    chair_notes = c.monitoring_client.list_notifications(uid("alco_chair"), unread_only=True)
    assert any(n.event_type == "RateProposalSubmitted" for n in chair_notes)
    p = c.rate_policy_client.decide_proposal(CHAIR, p.id, DecisionType.APPROVE, "Утвердить")
    assert p.status == ProposalStatus.APPROVED
    rp = c.rate_policy_client
    assert rp.get_current_rate(pid("DEP_RET_BYN_6M"), date.today()).rate == D("11.000")
    assert rp.get_current_rate(pid("DEP_RET_BYN_6M"), LATER).rate == D("10.500")
    assert c.analysis_client.get_scenario(sc.id).status == ScenarioStatus.OUTDATED
    types = [e["event_type"] for e in c.events.journal]
    assert {"ImpactScenarioCalculated", "RateProposalSubmitted", "RateProposalDecided",
            "ProductRateChanged"} <= set(types)


def test_role_and_input_checks(fresh):
    c = fresh
    with pytest.raises(ForbiddenError):
        c.rate_policy_client.create_proposal(ANALYST, pid("DEP_RET_BYN_6M"), D("10.5"), LATER, WHY)
    with pytest.raises(ValidationError):
        c.rate_policy_client.create_proposal(MANAGER, pid("DEP_RET_BYN_6M"), D("10.5"), date.today(), WHY)
    with pytest.raises(ValidationError):
        c.rate_policy_client.create_proposal(MANAGER, pid("DEP_RET_BYN_6M"), D("7.5"), LATER, WHY)
    with pytest.raises(PreconditionError):
        c.rate_policy_client.create_proposal(MANAGER, pid("LOAN_RET_BYN_CONS"), D("16"), LATER, WHY)
    with pytest.raises(ForbiddenError):
        c.rate_policy_client.decide_proposal(MANAGER, prop_id("P2"), DecisionType.APPROVE, None)


def test_reject_and_revise(fresh):
    c = fresh
    with pytest.raises(ValidationError):
        c.rate_policy_client.decide_proposal(CHAIR, prop_id("P2"), DecisionType.REJECT, "")
    p = c.rate_policy_client.decide_proposal(CHAIR, prop_id("P2"), DecisionType.REJECT, "Нужен расчет на 6 мес.")
    assert p.status == ProposalStatus.REJECTED
    p = c.rate_policy_client.revise_proposal(MANAGER, p.id, proposed_rate=D("11.25"))
    assert p.status == ProposalStatus.DRAFT and p.impact_scenario_id is None
    assert len(c.rate_policy_client.list_decisions(p.id)) == 1


def test_indicator_value_triggers_monitoring(fresh):
    c = fresh
    today = date.today()
    v = c.market_client.record_value(ANALYST, "DEPOSIT_MARKET_BYN", today, D("9.5"))
    assert v.value == D("9.5000")
    with pytest.raises(PreconditionError):
        c.market_client.record_value(ANALYST, "DEPOSIT_MARKET_BYN", today, D("9.6"))
    a1 = c.monitoring_client.get_alert(stable_id("alert:A1"))
    assert a1.status == AlertStatus.RESOLVED


def test_close_period_and_nim_rule(fresh):
    c = fresh
    with pytest.raises(ForbiddenError):
        c.finance_client.close_period(MANAGER, SEP)
    p = c.finance_client.close_period(ANALYST, SEP)
    assert p.status.value == "CLOSED" and c.finance_client.get_bank_metrics(SEP) is not None
    with pytest.raises(PreconditionError):
        c.finance_client.close_period(ANALYST, SEP)
    with pytest.raises(PreconditionError):
        c.monitoring_client.create_rule(RISK, "ЧПМ не ниже 5,5 %", RuleType.MIN_NIM, None,
                                        Comparison.LESS_THAN, D("5.5"), Severity.CRITICAL)
    rule = c.monitoring_client.create_rule(RISK, "Депозит 6 мес.: не выше рынка", RuleType.SPREAD_TO_BENCHMARK,
                                           pid("DEP_RET_BYN_6M"), Comparison.GREATER_THAN, D("0"),
                                           Severity.CRITICAL)
    status = c.monitoring_client.get_rule_status(rule.id)
    assert status.is_violated
    alert = c.monitoring_client.list_alerts(AlertFilterDTO(status=AlertStatus.OPEN,
                                                           product_id=pid("DEP_RET_BYN_6M")))[0]
    assert alert.severity == Severity.CRITICAL
    assert c.monitoring_client.alert_statistics().open_critical == 1
    with pytest.raises(ForbiddenError):
        c.monitoring_client.acknowledge_alert(ANALYST, alert.id)
    assert c.monitoring_client.acknowledge_alert(RISK, alert.id).status == AlertStatus.ACKNOWLEDGED
    with pytest.raises(PreconditionError):
        c.monitoring_client.acknowledge_alert(RISK, alert.id)


def test_notification_belongs_to_recipient(fresh):
    c = fresh
    note = c.monitoring_client.list_notifications(uid("risk_manager"))[0]
    with pytest.raises(ForbiddenError):
        c.monitoring_client.mark_notification_read(ANALYST, note.id)
    assert c.monitoring_client.mark_notification_read(RISK, note.id).is_read
