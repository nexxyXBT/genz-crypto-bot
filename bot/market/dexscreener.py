import httpx
from typing import Any, Dict, List, Optional

DEXSCREENER_SEARCH_URL = "https://api.dexscreener.com/latest/dex/search"


async def fetch_dexscreener_token(address: str) -> Dict[str, Any]:
    '''
    Query DexScreener public API for a token contract address.
    Returns a normalized dict with the top trading pair and aggregate stats.
    '''
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(DEXSCREENER_SEARCH_URL, params={"q": address})
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        return {"found": False, "error": f"DexScreener request failed: {type(e).__name__}"}

    pairs: List[Dict[str, Any]] = data.get("pairs") or []
    if not pairs:
        return {"found": False, "error": None}

    addr_lower = address.lower()
    exact_pairs = [
        p for p in pairs
        if (p.get("baseToken", {}).get("address", "").lower() == addr_lower)
        or (p.get("quoteToken", {}).get("address", "").lower() == addr_lower)
    ]
    target_pairs = exact_pairs if exact_pairs else pairs

    def sort_key(p: Dict[str, Any]):
        liq = (p.get("liquidity") or {}).get("usd") or 0
        vol = (p.get("volume") or {}).get("h24") or 0
        return (liq, vol)

    target_pairs.sort(key=sort_key, reverse=True)
    top = target_pairs[0]

    base = top.get("baseToken") or {}
    quote = top.get("quoteToken") or {}
    txns_24h = (top.get("txns") or {}).get("h24") or {}
    price_change = top.get("priceChange") or {}
    volume = top.get("volume") or {}
    liquidity = top.get("liquidity") or {}

    image_url = None
    website = None
    twitter = None
    telegram = None
    for p in target_pairs:
        info = p.get("info") or {}
        if not image_url:
            image_url = info.get("imageUrl")
        if not website:
            websites = info.get("websites") or []
            if websites and isinstance(websites[0], dict):
                website = websites[0].get("url")
        for s in info.get("socials") or []:
            if not isinstance(s, dict):
                continue
            s_type = (s.get("type") or "").lower()
            s_url = s.get("url")
            if not s_url:
                continue
            if not twitter and s_type in ("twitter", "x"):
                twitter = s_url
            elif not telegram and s_type == "telegram":
                telegram = s_url
        if website and twitter and telegram:
            break

    total_liquidity_usd = sum(
        float((p.get("liquidity") or {}).get("usd") or 0) for p in target_pairs
    )
    total_volume_24h = sum(
        float((p.get("volume") or {}).get("h24") or 0) for p in target_pairs
    )

    return {
        "found": True,
        "error": None,
        "pair_count": len(target_pairs),
        "chain_id": top.get("chainId"),
        "dex_id": top.get("dexId"),
        "pair_address": top.get("pairAddress"),
        "url": top.get("url"),
        "name": base.get("name"),
        "symbol": base.get("symbol"),
        "quote_symbol": quote.get("symbol"),
        "price_usd": _to_float(top.get("priceUsd")),
        "liquidity_usd": _to_float(liquidity.get("usd")),
        "total_liquidity_usd": total_liquidity_usd if total_liquidity_usd > 0 else None,
        "fdv": _to_float(top.get("fdv")),
        "market_cap": _to_float(top.get("marketCap")),
        "volume_24h": _to_float(volume.get("h24")),
        "total_volume_24h": total_volume_24h if total_volume_24h > 0 else None,
        "price_change_1h": _to_float(price_change.get("h1")),
        "price_change_6h": _to_float(price_change.get("h6")),
        "price_change_24h": _to_float(price_change.get("h24")),
        "buys_24h": txns_24h.get("buys"),
        "sells_24h": txns_24h.get("sells"),
        "pair_created_at": top.get("pairCreatedAt"),
        "image_url": image_url,
        "website": website,
        "twitter": twitter,
        "telegram": telegram,
    }


def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None
