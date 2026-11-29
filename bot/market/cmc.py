import httpx
from typing import Any, Dict
from bot.config import CMC_API_KEY

CMC_BASE = "https://pro-api.coinmarketcap.com"


async def fetch_cmc_token(address: str) -> Dict[str, Any]:
    '''
    Query CoinMarketCap Pro API by contract address.
    Step 1: /v2/cryptocurrency/info?address={address} to resolve CMC ID & metadata.
    Step 2: /v2/cryptocurrency/quotes/latest?id={id} for market metrics.
    Gracefully returns found=False if CMC_API_KEY is not configured or token is unlisted.
    '''
    if not CMC_API_KEY:
        return {"found": False, "configured": False, "error": "CMC_API_KEY not set"}

    headers = {
        "X-CMC_PRO_API_KEY": CMC_API_KEY,
        "Accept": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            info_resp = await client.get(
                f"{CMC_BASE}/v2/cryptocurrency/info",
                headers=headers,
                params={"address": address.lower() if address.startswith(("0x", "0X")) else address},
            )
            if info_resp.status_code == 400:
                return {"found": False, "configured": True, "error": None}
            info_resp.raise_for_status()
            info_json = info_resp.json()
            info_data = info_json.get("data") or {}
            if not info_data:
                return {"found": False, "configured": True, "error": None}

            cmc_id = next(iter(info_data.keys()))
            meta = info_data[cmc_id]

            quote_resp = await client.get(
                f"{CMC_BASE}/v2/cryptocurrency/quotes/latest",
                headers=headers,
                params={"id": cmc_id},
            )
            quote_resp.raise_for_status()
            quote_json = quote_resp.json()
            token_q = (quote_json.get("data") or {}).get(str(cmc_id)) or {}
            usd = (token_q.get("quote") or {}).get("USD") or {}

            return {
                "found": True,
                "configured": True,
                "error": None,
                "cmc_id": cmc_id,
                "name": meta.get("name") or token_q.get("name"),
                "symbol": meta.get("symbol") or token_q.get("symbol"),
                "slug": meta.get("slug"),
                "category": meta.get("category"),
                "cmc_rank": token_q.get("cmc_rank"),
                "price_usd": usd.get("price"),
                "market_cap": usd.get("market_cap"),
                "fdv": usd.get("fully_diluted_market_cap"),
                "volume_24h": usd.get("volume_24h"),
                "volume_change_24h": usd.get("volume_change_24h"),
                "percent_change_1h": usd.get("percent_change_1h"),
                "percent_change_24h": usd.get("percent_change_24h"),
                "percent_change_7d": usd.get("percent_change_7d"),
                "percent_change_30d": usd.get("percent_change_30d"),
                "circulating_supply": token_q.get("circulating_supply"),
                "total_supply": token_q.get("total_supply"),
                "max_supply": token_q.get("max_supply"),
                "platform": (meta.get("platform") or {}).get("name"),
            }
    except Exception as e:
        return {"found": False, "configured": True, "error": f"CMC error: {type(e).__name__}"}
