"""Settings, Firefly metadata, bank profiles and learned rules."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from ..config import ROOT, get_settings
from ..db.models import BankProfile, Rule
from ..db.session import get_session
from ..firefly.client import FireflyClient, FireflyError
from ..pipeline import llm, runner

router = APIRouter(prefix="/api", tags=["settings"])
EDITABLE = {"llm_model", "vlm_model", "vlm_crosscheck", "ocr_engine", "firefly_dry_run"}


@router.get("/settings")
async def read_settings():
    s = get_settings()
    try:
        models = await llm.list_models()
        ollama_error = None
    except Exception as exc:  # noqa: BLE001
        models, ollama_error = [], str(exc)
    return {
        "firefly_url": s.firefly_url,
        "firefly_token_set": bool(s.firefly_token),
        "firefly_dry_run": s.firefly_dry_run,
        "ollama_url": s.ollama_url,
        "llm_model": s.llm_model,
        "vlm_model": s.vlm_model,
        "vlm_crosscheck": s.vlm_crosscheck,
        "ocr_engine": s.ocr_engine,
        "default_currency": s.default_currency,
        "ollama_models": models,
        "ollama_error": ollama_error,
    }


def _persist_env(updates: dict) -> None:
    env = ROOT / ".env"
    lines = env.read_text().splitlines() if env.exists() else []
    keys = {k.upper(): v for k, v in updates.items()}
    out = []
    for line in lines:
        key = line.split("=", 1)[0].strip()
        if key in keys:
            out.append(f"{key}={keys.pop(key)}")
        else:
            out.append(line)
    out.extend(f"{k}={v}" for k, v in keys.items())
    env.write_text("\n".join(out) + "\n")


@router.patch("/settings")
async def update_settings(updates: dict):
    s = get_settings()
    unknown = set(updates) - EDITABLE
    if unknown:
        raise HTTPException(422, f"Not editable: {', '.join(sorted(unknown))}")
    if updates.get("ocr_engine") not in (None, "apple_vision", "paddle"):
        raise HTTPException(422, "ocr_engine must be apple_vision or paddle")
    for key, value in updates.items():
        setattr(s, key, value)
    _persist_env({k: str(v).lower() if isinstance(v, bool) else v for k, v in updates.items()})
    return await read_settings()


@router.post("/settings/test-firefly")
async def test_firefly():
    try:
        async with FireflyClient() as ff:
            about = await ff.about()
    except FireflyError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "version": about.get("version"), "api_version": about.get("api_version")}


@router.get("/firefly/meta")
async def firefly_metadata(refresh: bool = False):
    return await runner.firefly_meta(force=refresh)


# ---------------------------------------------------------------- profiles

class ProfileIn(BaseModel):
    name: str
    asset_account_id: str
    asset_account_name: str = ""
    currency: str = "CHF"
    keywords: str = ""
    iban_fragment: str = ""
    hints: str = ""


@router.get("/profiles")
def list_profiles(session: Session = Depends(get_session)):
    return session.exec(select(BankProfile).order_by(BankProfile.name)).all()


@router.post("/profiles")
def create_profile(data: ProfileIn, session: Session = Depends(get_session)):
    profile = BankProfile(**data.model_dump())
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return profile


@router.put("/profiles/{profile_id}")
def update_profile(profile_id: int, data: ProfileIn, session: Session = Depends(get_session)):
    profile = session.get(BankProfile, profile_id)
    if not profile:
        raise HTTPException(404)
    for key, value in data.model_dump().items():
        setattr(profile, key, value)
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return profile


@router.delete("/profiles/{profile_id}")
def delete_profile(profile_id: int, session: Session = Depends(get_session)):
    profile = session.get(BankProfile, profile_id)
    if profile:
        session.delete(profile)
        session.commit()
    return {"ok": True}


# ---------------------------------------------------------------- rules

class RuleIn(BaseModel):
    pattern: str
    counterparty_account_id: str | None = None
    counterparty_name: str | None = None
    category: str | None = None
    budget_id: str | None = None


@router.get("/rules")
def list_rules(session: Session = Depends(get_session)):
    return session.exec(select(Rule).order_by(Rule.pattern)).all()


@router.post("/rules")
def create_rule(data: RuleIn, session: Session = Depends(get_session)):
    rule = Rule(**data.model_dump())
    rule.pattern = rule.pattern.lower().strip()
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, data: RuleIn, session: Session = Depends(get_session)):
    rule = session.get(Rule, rule_id)
    if not rule:
        raise HTTPException(404)
    for key, value in data.model_dump().items():
        setattr(rule, key, value)
    rule.pattern = rule.pattern.lower().strip()
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return rule


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, session: Session = Depends(get_session)):
    rule = session.get(Rule, rule_id)
    if rule:
        session.delete(rule)
        session.commit()
    return {"ok": True}
