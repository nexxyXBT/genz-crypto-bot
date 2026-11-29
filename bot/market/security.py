from dotenv import load_dotenv
load_dotenv()
import os
import httpx
from typing import Any, Dict, List, Optional

GOPLUS_CHAIN_IDS = {
    "ethereum": "1",
    "eth": "1",
    "bsc": "56",
    "bnb": "56",
    "bnb chain": "56",
    "polygon": "137",
    "arbitrum": "42161",
    "optimism": "10",
    "avalanche": "43114",
    "base": "8453",
}


async def fetch_solana_rugcheck(address: str) -> Dict[str, Any]:
    url = f"https://api.rugcheck.xyz/v1/tokens/{address}/report"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(url, headers={"Accept": "application/json"})
            if resp.status_code != 200:
                return {"available": False, "source": "RugCheck"}
            data = resp.json()
    except Exception:
        return {"available": False, "source": "RugCheck"}

    top_holders = data.get("topHolders") or []
    top10_pct = sum(float(h.get("pct") or 0) for h in top_holders[:10])
    # RugCheck sometimes returns pct as 0-100 or 0-1; normalize if needed
    if 0 < top10_pct <= 1.0 and any(float(h.get("pct") or 0) < 1 for h in top_holders[:3]):
        top10_pct *= 100.0

    risks = data.get("risks") or []
    risk_notes: List[str] = []
    for r in risks[:5]:
        name = r.get("name") or r.get("description")
        level = r.get("level")
        if name:
            risk_notes.append(f"{name} ({level})" if level else name)

    token_meta = data.get("token") or {}
    mint_auth = bool(token_meta.get("mintAuthority"))
    freeze_auth = bool(token_meta.get("freezeAuthority"))

    return {
        "available": True,
        "source": "RugCheck",
        "risk_score": data.get("score"),
        "top10_holder_pct": round(top10_pct, 2) if top_holders else None,
        "holder_count": data.get("totalHolders"),
        "mint_authority": mint_auth,
        "freeze_authority": freeze_auth,
        "insiders_detected": data.get("totalMarketLiquidity") is not None and bool(data.get("graphInsidersDetected")),
        "risk_notes": risk_notes,
    }


async def fetch_evm_goplus(chain: str, address: str) -> Dict[str, Any]:
    chain_id = GOPLUS_CHAIN_IDS.get(chain.strip().lower())
    if not chain_id:
        return {"available": False, "source": "GoPlus"}

    url = f"https://api.gopluslabs.io/api/v1/token_security/{chain_id}"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(url, params={"contract_addresses": address.lower()})
            if resp.status_code != 200:
                return {"available": False, "source": "GoPlus"}
            payload = resp.json()
    except Exception:
        return {"available": False, "source": "GoPlus"}

    result = (payload.get("result") or {}).get(address.lower())
    if not result:
        return {"available": False, "source": "GoPlus"}

    holders = result.get("holders") or []
    top10_pct = sum(float(h.get("percent") or 0) * 100.0 for h in holders[:10])

    risk_notes: List[str] = []
    if result.get("is_honeypot") == "1":
        risk_notes.append("HONEYPOT DETECTED (cannot sell)")
    if result.get("is_open_source") == "0":
        risk_notes.append("Contract source code NOT verified")
    if result.get("hidden_owner") == "1":
        risk_notes.append("Hidden owner detected")
    if result.get("is_mintable") == "1":
        risk_notes.append("Token is mintable")
    if result.get("owner_change_balance") == "1":
        risk_notes.append("Owner can modify balances")

    buy_tax = float(result.get("buy_tax") or 0) * 100.0
    sell_tax = float(result.get("sell_tax") or 0) * 100.0
    if buy_tax >= 5 or sell_tax >= 5:
        risk_notes.append(f"High tax: {buy_tax:.1f}% buy / {sell_tax:.1f}% sell")

    return {
        "available": True,
        "source": "GoPlus",
        "top10_holder_pct": round(top10_pct, 2) if holders else None,
        "holder_count": int(result["holder_count"]) if result.get("holder_count") else None,
        "is_honeypot": result.get("is_honeypot") == "1",
        "buy_tax_pct": round(buy_tax, 2),
        "sell_tax_pct": round(sell_tax, 2),
        "risk_notes": risk_notes,
    }



async def fetch_solana_rpc_holders(address: str) -> Dict[str, Any]:
    rpc_url = os.getenv("SOLANA_RPC_URL") or "https://api.mainnet-beta.solana.com"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            r_supply = await client.post(
                rpc_url,
                json={"jsonrpc": "2.0", "id": 1, "method": "getTokenSupply", "params": [address]},
            )
            r_largest = await client.post(
                rpc_url,
                json={"jsonrpc": "2.0", "id": 2, "method": "getTokenLargestAccounts", "params": [address]},
            )
            supply_val = ((r_supply.json().get("result") or {}).get("value") or {}).get("uiAmount")
            accounts = ((r_largest.json().get("result") or {}).get("value") or [])
    except Exception:
        return {"available": False, "source": "Solana RPC"}

    if not supply_val or not accounts:
        return {"available": False, "source": "Solana RPC"}

    top10_sum = sum(float(a.get("uiAmount") or 0) for a in accounts[:10])
    top10_pct = (top10_sum / float(supply_val)) * 100.0
    return {
        "available": True,
        "source": "Solana RPC",
        "top10_holder_pct": round(top10_pct, 2),
        "holder_count": None,
        "risk_notes": [],
    }


async def fetch_token_security(address: str, chain: Optional[str]) -> Dict[str, Any]:
    if not chain:
        return {"available": False, "source": "None"}
    c = chain.strip().lower()
    if c == "solana":
        res = await fetch_solana_rugcheck(address)
        if res.get("available") and res.get("top10_holder_pct") is not None:
            return res
        return await fetch_solana_rpc_holders(address)
    if c in GOPLUS_CHAIN_IDS:
        return await fetch_evm_goplus(c, address)
    return {"available": False, "source": "Unsupported"}
