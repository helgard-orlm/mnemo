"""
PoW challenge/verify endpoints.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.pow import make_challenge, verify_solution, make_pow_pass
from app.core.config import cfg

router = APIRouter(prefix="/api/pow")


@router.get("/challenge")
async def challenge(purpose: str = "register"):
    """
    Get a PoW challenge.
    purpose: register (easy) | publish (harder)
    """
    difficulty = (
        cfg.POW_PUBLISH_DIFFICULTY
        if purpose == "publish"
        else cfg.POW_REGISTER_DIFFICULTY
    )
    return make_challenge(difficulty=difficulty)


class VerifyRequest(BaseModel):
    token: str    # signed challenge token from /challenge
    nonce: str    # solution found by client


@router.post("/verify")
async def verify(body: VerifyRequest):
    """
    Verify PoW solution. Returns a pow_pass token usable for 10 min.
    """
    result = verify_solution(body.token, body.nonce)
    if not result:
        raise HTTPException(400, "Invalid PoW solution or expired challenge")

    pass_token = make_pow_pass(result["challenge"], result["difficulty"])
    return {
        "ok": True,
        "pow_pass": pass_token,
        "message": "PoW verified. Use pow_pass in your next request."
    }
