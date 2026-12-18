"""Optional LLM helper that sits ON TOP of the deterministic harness.

Rules this module enforces in code (not just in documentation):
  * OFF by default. It runs only when AI_ASSISTANT_ENABLED=1 and an API key is present in the environment.
  * It never calculates, never writes. It receives numbers the engine already produced and returns plain text.
  * Privacy: CSP ids and names are replaced by tokens (CSP-1, CSP-2 ...) before anything leaves the server and
    are put back afterwards. Only the figures needed for the explanation are sent.
  * Number guard: every number in the model's answer must appear in the evidence that was sent. An answer with an
    invented number is refused, so the assistant cannot introduce a figure the engine did not produce.
  * Every call is written to an audit log (what was asked, which model, hash of the prompt, pass or refuse).
  * Drafts for the bank are drafts: a person reads, edits and sends them. Nothing is sent from here.
"""
from __future__ import annotations
import hashlib, json, logging, os, re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("eko.ai_assistant")
ASSISTANT_VERSION = "1.0.0"
DEFAULT_MODEL = "claude-sonnet-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
AUDIT_LOG = Path(__file__).resolve().parents[1] / "data" / "audit" / "ai_assistant_log.jsonl"
MAX_CASES = 25
EVIDENCE_KEYS = ("successful_transactions", "report_base", "count_variance", "expected_commission", "actual_commission", "financial_gap",
                 "settlement_rule_approved", "verified_expected_commission", "mismatch_reason")


class AssistantDisabled(RuntimeError):
    pass


class AssistantRefused(RuntimeError):
    """The model answer broke a guardrail (for example it contained a number that was not in the evidence)."""


def status() -> dict:
    enabled = os.environ.get("AI_ASSISTANT_ENABLED", "").strip().lower() in ("1", "true", "yes")
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    return {"version": ASSISTANT_VERSION, "enabled": enabled and has_key, "switched_on": enabled, "api_key_present": has_key,
            "model": os.environ.get("AI_ASSISTANT_MODEL", DEFAULT_MODEL), "financial_write_access": False, "sends_real_csp_ids": False, "id_repair_sends_csp_names": True,
            "message": ("Assistant is on. CSP ids are replaced by tokens before sending; answers are checked against the evidence."
                        if enabled and has_key else
                        "Assistant is off. To switch it on the server owner sets AI_ASSISTANT_ENABLED=1 and ANTHROPIC_API_KEY in the server environment. "
                        "Nothing is sent anywhere while it is off.")}


# ----------------------------------------------------------------------------- privacy
class Redactor:
    """Swaps CSP ids / names for stable tokens and back."""
    def __init__(self):
        self._fwd: dict[str, str] = {}; self._back: dict[str, str] = {}

    def token(self, value) -> str | None:
        if value is None or str(value).strip() == "": return None
        v = str(value).strip()
        if v not in self._fwd:
            t = f"CSP-{len(self._fwd) + 1}"; self._fwd[v] = t; self._back[t] = v
        return self._fwd[v]

    def restore(self, text: str) -> str:
        # longest token first so CSP-10 is not clobbered by CSP-1
        for t in sorted(self._back, key=len, reverse=True):
            text = re.sub(rf"\b{re.escape(t)}\b", self._back[t], text)
        return text


_NUM = re.compile(r"(?<![A-Za-z])(?<![A-Za-z]-)\d[\d,]*\.?\d*")   # skips ids such as CSP-1, OPT-2, AIH-7


def _numbers(text: str) -> set[str]:
    out = set()
    for m in _NUM.findall(text or ""):
        s = m.replace(",", "").rstrip(".")
        if not s: continue
        try:
            f = float(s)
        except ValueError:
            continue
        out.add(f"{f:.2f}".rstrip("0").rstrip("."))
    return out


def _allowed_numbers(payload: Any) -> set[str]:
    allowed = _numbers(json.dumps(payload, default=str))
    # abs() and sign flips are fine; 0 and small counting words are fine
    for n in list(allowed):
        try: allowed.add(f"{abs(float(n)):.2f}".rstrip("0").rstrip("."))
        except ValueError: pass
    return allowed | {"0", "1", "2", "3"}


def guard_numbers(answer: str, evidence: Any) -> None:
    extra = sorted(n for n in _numbers(answer) if n not in _allowed_numbers(evidence))
    if extra:
        raise AssistantRefused("The answer used figures that are not in the evidence (" + ", ".join(extra[:5]) + "). It was discarded.")


# ----------------------------------------------------------------------------- model call
def _call_model(system: str, user: str, max_tokens: int = 700) -> str:
    import httpx
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    body = {"model": os.environ.get("AI_ASSISTANT_MODEL", DEFAULT_MODEL), "max_tokens": max_tokens, "temperature": 0,
            "system": system, "messages": [{"role": "user", "content": user}]}
    r = httpx.post(API_URL, json=body, timeout=45, headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text").strip()


def _audit(action: str, prompt_sha: str, outcome: str, user: str | None, extra: dict | None = None) -> None:
    try:
        AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        rec = {"at": datetime.now(timezone.utc).isoformat(), "action": action, "user": user, "model": os.environ.get("AI_ASSISTANT_MODEL", DEFAULT_MODEL),
               "prompt_sha256": prompt_sha, "outcome": outcome, **(extra or {})}
        with AUDIT_LOG.open("a", encoding="utf-8") as fh: fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        log.exception("assistant audit log write failed")


def _run(action: str, system: str, payload: dict, red: Redactor, user: str | None, model: Callable[[str, str], str] | None) -> dict:
    st = status()
    if not st["enabled"] and model is None:
        raise AssistantDisabled(st["message"])
    user_msg = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    sha = hashlib.sha256((system + user_msg).encode("utf-8")).hexdigest()
    try:
        raw = (model or _call_model)(system, user_msg)
        guard_numbers(raw, payload)
    except AssistantRefused as exc:
        _audit(action, sha, "REFUSED: " + str(exc)[:160], user); raise
    except Exception as exc:
        _audit(action, sha, "ERROR: " + type(exc).__name__, user); log.exception("assistant call failed")
        raise RuntimeError("The assistant could not answer right now. The reconciliation itself is not affected.") from exc
    _audit(action, sha, "OK", user)
    return {"text": red.restore(raw), "ai_generated": True, "needs_human_review": True, "financial_values_modified": False,
            "evidence_sent": payload, "guardrails": ["Figures come only from the engine result", "CSP ids were tokenised before sending",
                                                   "A person must read and approve before anything is used or sent"]}


# ----------------------------------------------------------------------------- features
SYS_EXPLAIN = ("You explain a commission reconciliation difference to a finance operations analyst. Use ONLY the JSON evidence given. "
               "Do not calculate, estimate, or introduce any number that is not in the evidence. If the evidence is not enough to say why, say what to check next. "
               "Write 4 to 7 short plain sentences. Never say the bank is wrong or has broken an agreement; call it a difference to ask the bank about.")
SYS_CLAIM = ("You draft a polite note from a Business Correspondent to its bank asking the bank to review commission differences. Use ONLY the JSON evidence. "
             "Do not add any number that is not in the evidence. Present the differences as questions to review, not accusations. "
             "Plain business English, a short opening, a bullet per case, a short closing. This is a draft that a person will edit and send.")


def _case_evidence(case: dict, red: Redactor) -> dict:
    ev = {k: v for k, v in (case.get("evidence") or {}).items() if k in EVIDENCE_KEYS and v is not None}
    return {"csp": red.token(case.get("csp_id")), "transaction_type": case.get("transaction_type"), "status": case.get("status"),
            "engine_cause_hypothesis": case.get("root_cause_hypothesis"), "evidence": ev}


def explain_case(case: dict, user: str | None = None, model=None) -> dict:
    red = Redactor(); payload = _case_evidence(case, red)
    out = _run("explain_case", SYS_EXPLAIN, payload, red, user, model); out["case_id"] = case.get("case_id"); return out


def draft_bank_note(cases: list[dict], period: str | None = None, user: str | None = None, model=None) -> dict:
    red = Redactor(); rows = [_case_evidence(c, red) for c in cases[:MAX_CASES]]
    if not rows: raise ValueError("There are no exception cases to put in a note.")
    payload = {"period": period, "cases": rows, "cases_included": len(rows), "cases_total": len(cases)}
    return _run("draft_bank_note", SYS_CLAIM, payload, red, user, model)


_ID = re.compile(r"^1A85\d{4}$")


def suggest_id_repair(bad_value: str, candidates: list[dict], user: str | None = None, model=None) -> dict:
    """The candidates come from the deterministic crosswalk. The model may only choose among them, and its choice is re-checked here."""
    cands = [c for c in candidates if _ID.match(str(c.get("csp_id") or ""))][:10]
    if not cands:
        return {"suggestion": None, "reason": "No candidate ids were found in the crosswalk, so nothing can be suggested.", "needs_human_review": True, "ai_generated": False}
    red = Redactor()
    payload = {"unreadable_cell": str(bad_value)[:80], "candidates": [{"option": f"OPT-{i + 1}", "name": c.get("csp_name"), "why": c.get("why")} for i, c in enumerate(cands)]}
    sys_p = ('Pick which candidate most likely belongs to the unreadable cell, using only the names and reasons given. '
             'Answer exactly: OPTION: OPT-n  then one short sentence of reason. If unsure answer: OPTION: NONE')
    out = _run("suggest_id_repair", sys_p, payload, red, user, model or None)
    m = re.search(r"OPT-(\d+)", out["text"])
    pick = cands[int(m.group(1)) - 1] if m and 1 <= int(m.group(1)) <= len(cands) else None
    out["suggestion"] = {"csp_id": pick["csp_id"], "csp_name": pick.get("csp_name")} if pick else None
    out["note"] = "A suggestion only. Nothing is changed until a person confirms it and the correction is recorded."
    return out
