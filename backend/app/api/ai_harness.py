import logging
from fastapi import APIRouter, HTTPException, Query, Body
from app.api.reconciliation import load_result, _signature
from app.services.upload_metadata import load_metadata
from app.services.ai_harness import investigate_result, run_investigation_agent, HARNESS_VERSION, TOOL_CATALOG, run_tool

router = APIRouter()

@router.get('/status')
def harness_status():
    return {"enabled": True, "version": HARNESS_VERSION, "mode": "evidence-grounded-deterministic-investigation", "llm_provider_configured": False, "financial_write_access": False, "message": "Investigation tools are available. LLM-based reasoning is not configured; no financial values or rules are changed by this service."}

@router.post('/investigate')
def investigate(limit: int = Query(100, ge=1, le=500)):
    try:
        result = load_result()
        metadata = {"uploads": load_metadata(), "input_signature": _signature()}
        return run_investigation_agent(result, metadata, limit=limit)
    except FileNotFoundError:
        raise HTTPException(409, "No current reconciliation result. Upload current-period files and run reconciliation first.")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    except HTTPException:
        raise   # e.g. 'upload the current-period files first': a plain message for the user, not a server error
    except Exception as exc:
        logging.getLogger("eko.ai_harness").exception("investigation failed")
        raise HTTPException(500, "Harness investigation failed safely. Details are in the server log.")


@router.post('/triage')
def triage(limit: int = Query(100, ge=1, le=500)):
    """Prioritize current exceptions for human investigation; never applies fixes."""
    try:
        result = load_result()
        metadata = {"uploads": load_metadata(), "input_signature": _signature()}
        return run_investigation_agent(result, metadata, limit=limit)
    except FileNotFoundError:
        raise HTTPException(409, "No current reconciliation result. Upload current-period files and run reconciliation first.")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    except HTTPException:
        raise   # e.g. 'upload the current-period files first': a plain message for the user, not a server error
    except Exception as exc:
        logging.getLogger("eko.ai_harness").exception("triage failed")
        raise HTTPException(500, "Investigation triage failed safely. Details are in the server log.")


@router.get('/tools')
def list_tools():
    return {"version": HARNESS_VERSION, "tools": TOOL_CATALOG, "mode": "read-only deterministic tools", "financial_write_access": False}

@router.post('/tools/{tool_name}')
def execute_tool(tool_name: str, payload: dict = Body(default={} )):
    try:
        return run_tool(tool_name, payload)
    except FileNotFoundError:
        raise HTTPException(409, "Current-period source/result is unavailable. Upload sources and run reconciliation first.")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        logging.getLogger("eko.ai_harness").exception("tool failed")
        raise HTTPException(409, "Tool could not complete safely. Details are in the server log.")


# ---- Optional LLM helper (off unless the server owner switches it on; see services/ai_assistant.py) -------------------------------
from app.services import ai_assistant


def _assistant_guard(fn):
    st = ai_assistant.status()
    if not st["enabled"]:                       # say 'off' first, before touching any data
        raise HTTPException(503, st["message"])
    try:
        return fn()
    except ai_assistant.AssistantDisabled as exc:
        raise HTTPException(503, str(exc))
    except ai_assistant.AssistantRefused as exc:
        raise HTTPException(422, str(exc))
    except FileNotFoundError:
        raise HTTPException(409, "No current reconciliation result. Upload current-period files and run reconciliation first.")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except HTTPException:
        raise
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))


def _current_cases(limit: int = 500):
    result = load_result()
    return run_investigation_agent(result, {"uploads": load_metadata(), "input_signature": _signature()}, limit=limit)


@router.get('/assistant/status')
def assistant_status():
    return ai_assistant.status()


@router.post('/assistant/explain')
def assistant_explain(payload: dict = Body(default={})):
    """Plain-language explanation of ONE exception (by case_id, or csp_id + transaction_type)."""
    def go():
        cases = _current_cases()["cases"]
        cid = str(payload.get("case_id") or "").strip()
        csp = str(payload.get("csp_id") or "").strip().upper(); tt = str(payload.get("transaction_type") or "").strip().upper()
        if not cid and not csp:
            raise ValueError("Give a case_id, or a csp_id with an optional transaction_type.")
        pick = [c for c in cases if (cid and c["case_id"] == cid) or (not cid and str(c.get("csp_id") or "").upper() == csp
                                                                     and (not tt or str(c.get("transaction_type") or "").upper() == tt))]
        if not pick: raise ValueError("That case is not in the current exception queue.")
        return ai_assistant.explain_case(pick[0])
    return _assistant_guard(go)


@router.post('/assistant/bank-note')
def assistant_bank_note(payload: dict = Body(default={})):
    """Draft (never sent) note to the bank about the most urgent differences."""
    def go():
        n = max(1, min(int(payload.get("limit", 10)), ai_assistant.MAX_CASES))
        cases = _current_cases()["cases"]
        only = str(payload.get("status") or "").strip()
        if only: cases = [c for c in cases if c.get("status") == only]
        return ai_assistant.draft_bank_note(cases[:n], period=payload.get("period"))
    return _assistant_guard(go)


@router.post('/assistant/id-repair')
def assistant_id_repair(payload: dict = Body(default={})):
    """Suggest which real CSP an unreadable id cell belongs to. Candidates come from the BC identity crosswalk only."""
    def go():
        import difflib
        import pandas as pd
        from app.api.upload import CSP_IDENTITY
        raw = str(payload.get("raw_value") or "").strip(); hint = " ".join(str(payload.get("csp_name") or raw).upper().split())
        if not raw and not hint: raise ValueError("Give the unreadable cell as raw_value, and the CSP name if known.")
        if not CSP_IDENTITY.exists(): raise ValueError("No BC identity crosswalk is available. Upload the BC report first.")
        df = pd.read_csv(CSP_IDENTITY, dtype=str).fillna("")
        if "csp_id" not in df or "csp_name" not in df: raise ValueError("The identity crosswalk has an unexpected layout.")
        df["n"] = df["csp_name"].str.upper().str.split().str.join(" ")
        scored = sorted(((difflib.SequenceMatcher(None, hint, n).ratio(), i, nm) for i, n, nm in zip(df.csp_id, df.n, df.csp_name)), reverse=True)
        cands = [{"csp_id": i, "csp_name": nm, "why": f"name similarity {int(s * 100)} percent"} for s, i, nm in scored if s >= 0.75][:5]
        return ai_assistant.suggest_id_repair(raw, cands)
    return _assistant_guard(go)
