import json, pytest
from app.services import ai_assistant as A

CASE = {"case_id": "AIH-X", "csp_id": "1A850001", "transaction_type": "APY", "status": "Shortfall", "root_cause_hypothesis": "Potential commission shortfall",
        "evidence": {"expected_commission": 600.0, "actual_commission": 360.0, "financial_gap": -240.0, "count_variance": 4}}


def fake(answer):
    seen = {}
    def m(system, user):
        seen["user"] = user; return answer
    m.seen = seen; return m


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("AI_ASSISTANT_ENABLED", raising=False); monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert A.status()["enabled"] is False
    with pytest.raises(A.AssistantDisabled): A.explain_case(CASE)


def test_needs_both_switch_and_key(monkeypatch):
    monkeypatch.setenv("AI_ASSISTANT_ENABLED", "1"); monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert A.status()["enabled"] is False
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x"); assert A.status()["enabled"] is True


def test_csp_id_is_tokenised_and_restored(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "AUDIT_LOG", tmp_path / "a.jsonl")
    m = fake("CSP-1 was paid 360 against 600 expected, a gap of 240.")
    out = A.explain_case(CASE, model=m)
    assert "1A850001" not in m.seen["user"] and "CSP-1" in m.seen["user"]      # nothing real leaves the server
    assert "1A850001" in out["text"] and out["financial_values_modified"] is False and out["needs_human_review"] is True


def test_invented_number_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "AUDIT_LOG", tmp_path / "a.jsonl")
    with pytest.raises(A.AssistantRefused): A.explain_case(CASE, model=fake("The bank owes 99999 rupees."))
    assert "REFUSED" in (tmp_path / "a.jsonl").read_text()


def test_every_call_is_audited(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "AUDIT_LOG", tmp_path / "a.jsonl")
    A.explain_case(CASE, model=fake("Paid 360, expected 600."))
    rec = json.loads((tmp_path / "a.jsonl").read_text().splitlines()[0])
    assert rec["action"] == "explain_case" and rec["outcome"] == "OK" and len(rec["prompt_sha256"]) == 64


def test_bank_note_caps_cases_and_needs_cases(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "AUDIT_LOG", tmp_path / "a.jsonl")
    with pytest.raises(ValueError): A.draft_bank_note([], model=fake("x"))
    many = [dict(CASE, csp_id=f"1A85{i:04d}") for i in range(40)]
    m = fake("Please review the listed cases.")
    A.draft_bank_note(many, period="2026-11", model=m)
    assert json.loads(m.seen["user"])["cases_included"] == A.MAX_CASES


def test_id_repair_can_only_pick_a_candidate(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "AUDIT_LOG", tmp_path / "a.jsonl")
    cands = [{"csp_id": "1A850007", "csp_name": "Ravi Kumar", "why": "name similarity 90 percent"}, {"csp_id": "bad", "csp_name": "x", "why": "y"}]
    ok = A.suggest_id_repair("f", cands, model=fake("OPTION: OPT-1 closest name"))
    assert ok["suggestion"]["csp_id"] == "1A850007"
    none = A.suggest_id_repair("f", cands, model=fake("OPTION: OPT-9"))
    assert none["suggestion"] is None
    assert A.suggest_id_repair("f", [], model=fake("x"))["suggestion"] is None


def test_routes_report_off_state(monkeypatch):
    monkeypatch.delenv("AI_ASSISTANT_ENABLED", raising=False)
    from app.api import ai_harness as api
    assert api.assistant_status()["enabled"] is False
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e: api.assistant_bank_note({})
    assert e.value.status_code == 503
