import asyncio
import time
from typing import Any, Dict, List, Optional

from bot.market.cmc import fetch_cmc_token
from bot.market.dexscreener import fetch_dexscreener_token
from bot.market.security import fetch_token_security


async def analyze_token(
    address: str,
    chain_hint: str = "unknown",
    previous_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    '''
    Fetch CoinMarketCap and DexScreener in parallel, cross-reference data,
    compute deterministic risk flags, and compare against any previous report.
    '''
    cmc_data, dex_data = await asyncio.gather(
        fetch_cmc_token(address),
        fetch_dexscreener_token(address),
    )

    if not cmc_data.get("found") and not dex_data.get("found"):
        return {
            "found": False,
            "address": address,
            "chain_hint": chain_hint,
            "cmc_configured": cmc_data.get("configured", False),
            "errors": [e for e in [cmc_data.get("error"), dex_data.get("error")] if e],
        }

    name = cmc_data.get("name") or dex_data.get("name") or "Unknown Token"
    symbol = cmc_data.get("symbol") or dex_data.get("symbol") or "???"
    chain = dex_data.get("chain_id") or cmc_data.get("platform") or chain_hint

    price_usd = cmc_data.get("price_usd") if cmc_data.get("price_usd") is not None else dex_data.get("price_usd")
    market_cap = cmc_data.get("market_cap") if cmc_data.get("market_cap") is not None else dex_data.get("market_cap")
    fdv = cmc_data.get("fdv") if cmc_data.get("fdv") is not None else dex_data.get("fdv")
    volume_24h = cmc_data.get("volume_24h") if cmc_data.get("volume_24h") is not None else dex_data.get("total_volume_24h")
    liquidity_usd = dex_data.get("liquidity_usd")

    pair_age_hours: Optional[float] = None
    created_ms = dex_data.get("pair_created_at")
    if created_ms:
        pair_age_hours = max(0.0, (time.time() * 1000 - created_ms) / (1000 * 3600))

    red_flags: List[str] = []
    signals: List[str] = []

    if not cmc_data.get("found"):
        if cmc_data.get("configured"):
            red_flags.append("Not listed on CoinMarketCap (DEX-only or very new token).")
        else:
            signals.append("CoinMarketCap API key not configured; relying on DexScreener on-chain data.")

    if liquidity_usd is None:
        red_flags.append("DEX liquidity data is UNAVAILABLE.")
    elif liquidity_usd < 10_000:
        red_flags.append(f"Critically thin liquidity (${liquidity_usd:,.0f}) — extreme slippage / rug risk.")
    elif liquidity_usd < 50_000:
        red_flags.append(f"Low liquidity (${liquidity_usd:,.0f}) — high volatility and slippage risk.")
    elif liquidity_usd >= 500_000:
        signals.append(f"Solid top-pool liquidity (${liquidity_usd:,.0f}).")

    if liquidity_usd is not None and market_cap is not None and market_cap > 0:
        liq_ratio = (liquidity_usd / market_cap) * 100
        if liq_ratio < 2.0:
            red_flags.append(f"Liquidity-to-MCap ratio is very low ({liq_ratio:.2f}%) — easy to manipulate.")
    else:
        liq_ratio = None

    if pair_age_hours is not None:
        if pair_age_hours < 24:
            red_flags.append(f"Brand new trading pair ({pair_age_hours:.1f} hours old) — high early-launch risk.")
        elif pair_age_hours < 168:
            signals.append(f"Young pair ({pair_age_hours / 24:.1f} days old).")

    buys = dex_data.get("buys_24h")
    sells = dex_data.get("sells_24h")
    if buys is not None and sells is not None and (buys + sells) > 20:
        if sells > buys * 1.6:
            red_flags.append(f"Heavy sell pressure in 24h ({buys} buys vs {sells} sells).")
        elif buys > sells * 1.6:
            signals.append(f"Strong buy pressure in 24h ({buys} buys vs {sells} sells).")

    if cmc_data.get("price_usd") and dex_data.get("price_usd"):
        p_cmc = cmc_data["price_usd"]
        p_dex = dex_data["price_usd"]
        if p_cmc > 0:
            diff_pct = abs(p_cmc - p_dex) / p_cmc * 100
            if diff_pct > 5.0:
                red_flags.append(f"Price divergence of {diff_pct:.1f}% between CoinMarketCap and DEX pool.")

    comparison: Optional[Dict[str, Any]] = None
    if previous_report:
        prev_price = previous_report.get("price_usd")
        prev_liq = previous_report.get("liquidity_usd")
        price_delta = (
            ((price_usd - prev_price) / prev_price * 100)
            if (price_usd is not None and prev_price and prev_price > 0)
            else None
        )
        liq_delta = (
            ((liquidity_usd - prev_liq) / prev_liq * 100)
            if (liquidity_usd is not None and prev_liq and prev_liq > 0)
            else None
        )
        comparison = {
            "previous_timestamp": previous_report.get("created_at"),
            "price_delta_pct": price_delta,
            "liquidity_delta_pct": liq_delta,
        }

    security = await fetch_token_security(address, chain)

    buys_24h = dex_data.get("buys_24h")
    sells_24h = dex_data.get("sells_24h")
    buy_pressure_pct = None
    if buys_24h is not None and sells_24h is not None and (buys_24h + sells_24h) > 0:
        buy_pressure_pct = (buys_24h / (buys_24h + sells_24h)) * 100.0
        if (buys_24h + sells_24h) < 15:
            red_flags.append(f"Very low 24h trade activity ({buys_24h} buys / {sells_24h} sells) — basically flatlining.")
        elif buy_pressure_pct < 35:
            red_flags.append(f"Heavy sell pressure ({buy_pressure_pct:.0f}% buys vs {100 - buy_pressure_pct:.0f}% sells).")
        elif buy_pressure_pct > 75 and (buys_24h + sells_24h) >= 20:
            signals.append(f"Strong buy-side flow ({buy_pressure_pct:.0f}% buys).")

    vol_liq_ratio = None
    if volume_24h is not None and liquidity_usd and liquidity_usd > 0:
        vol_liq_ratio = volume_24h / liquidity_usd
        if vol_liq_ratio < 0.05:
            red_flags.append(f"Dead volume-to-liquidity ratio ({vol_liq_ratio:.2f}x) — stagnant pool.")
        elif vol_liq_ratio > 5.0:
            signals.append(f"High volume-to-liquidity churn ({vol_liq_ratio:.2f}x) — intense volatility or wash flow.")

    if security.get("available"):
        top10 = security.get("top10_holder_pct")
        if top10 is not None:
            if top10 >= 50:
                red_flags.append(f"Extreme holder concentration: top 10 hold {top10:.1f}% of supply (check Bubblemaps for bundles).")
            elif top10 >= 30:
                red_flags.append(f"Elevated holder concentration: top 10 hold {top10:.1f}% of supply.")
            else:
                signals.append(f"Relatively distributed top 10 holders ({top10:.1f}% of supply).")
        if security.get("is_honeypot"):
            red_flags.append("CRITICAL: GoPlus flags this token as a HONEYPOT.")
        if security.get("mint_authority"):
            red_flags.append("Solana mint authority is STILL ENABLED (supply can be inflated).")
        if security.get("freeze_authority"):
            red_flags.append("Solana freeze authority is STILL ENABLED (wallets can be frozen).")
        for note in (security.get("risk_notes") or [])[:3]:
            red_flags.append(f"{security['source']} flag: {note}")


    return {
        "found": True,
        "address": address,
        "name": name,
        "symbol": symbol,
        "chain": chain,
        "price_usd": price_usd,
        "market_cap": market_cap,
        "fdv": fdv,
        "volume_24h": volume_24h,
        "liquidity_usd": liquidity_usd,
        "liq_to_mcap_pct": liq_ratio,
        "pair_age_hours": pair_age_hours,
        "cmc": cmc_data,
        "dex": dex_data,
        "red_flags": red_flags,
        "security": security,
        "buy_pressure_pct": buy_pressure_pct,
        "vol_liq_ratio": vol_liq_ratio,
        "signals": signals,
        "comparison": comparison,
    }



BUBBLEMAPS_CHAIN_SLUGS = {
    "solana": "solana",
    "ethereum": "eth",
    "eth": "eth",
    "bsc": "bsc",
    "bnb": "bsc",
    "bnb chain": "bsc",
    "base": "base",
    "arbitrum": "arbitrum",
    "polygon": "polygon",
    "avalanche": "avalanche",
    "sonic": "sonic",
    "ton": "ton",
    "tron": "tron",
}


def build_bubblemaps_url(chain: Optional[str], address: str) -> Optional[str]:
    if not chain or not address:
        return None
    slug = BUBBLEMAPS_CHAIN_SLUGS.get(chain.strip().lower())
    if not slug:
        return None
    addr = address if slug == "solana" else address.lower()
    return f"https://v2.bubblemaps.io/map?address={addr}&chain={slug}"


def format_fact_sheet(report: Dict[str, Any]) -> str:
    '''Format the verified report into a strict Fact Sheet for Gemini.'''
    def fmt_usd(v: Optional[float]) -> str:
        if v is None:
            return "UNAVAILABLE"
        if v == 0:
            return "$0"
        if v < 0.01:
            return f"${v:.8f}".rstrip("0").rstrip(".")
        if v < 1:
            return f"${v:.4f}"
        return f"${v:,.2f}"

    def fmt_pct(v: Optional[float]) -> str:
        if v is None:
            return "UNAVAILABLE"
        return f"{v:+.2f}%"

    cmc = report.get("cmc") or {}
    dex = report.get("dex") or {}

    age_str = "UNAVAILABLE"
    if report.get("pair_age_hours") is not None:
        hrs = report["pair_age_hours"]
        age_str = f"{hrs:.1f} hours" if hrs < 48 else f"{hrs / 24:.1f} days"

    lines = [
        "=== VERIFIED TOKEN FACT SHEET ===",
        f"Name: {report['name']} ({report['symbol']})",
        f"Contract: {report['address']}",
        f"Chain: {report['chain']}",
        f"Price USD: {fmt_usd(report.get('price_usd'))}",
        f"Market Cap: {fmt_usd(report.get('market_cap'))}",
        f"FDV: {fmt_usd(report.get('fdv'))}",
        f"24h Volume: {fmt_usd(report.get('volume_24h'))}",
        f"Top Pool Liquidity: {fmt_usd(report.get('liquidity_usd'))}",
        f"DEX: {dex.get('dex_id') or 'UNAVAILABLE'} | Pair Age: {age_str}",
        f"24h Price Change: {fmt_pct(cmc.get('percent_change_24h') if cmc.get('percent_change_24h') is not None else dex.get('price_change_24h'))}",
        f"24h Txns (Buys / Sells): {dex.get('buys_24h', 'UNAVAILABLE')} / {dex.get('sells_24h', 'UNAVAILABLE')}",
        f"Buy Pressure: {f"{report['buy_pressure_pct']:.1f}% buys" if report.get('buy_pressure_pct') is not None else 'UNAVAILABLE'}",
        f"Volume / Liquidity Ratio: {f"{report['vol_liq_ratio']:.2f}x" if report.get('vol_liq_ratio') is not None else 'UNAVAILABLE'}",
        f"Top 10 Holders Share: {f"{(report.get('security') or {}).get('top10_holder_pct'):.1f}% ({(report.get('security') or {}).get('source')})" if (report.get('security') or {}).get('top10_holder_pct') is not None else 'UNAVAILABLE (check Bubblemaps link)'}",
        f"Holder Count: {(report.get('security') or {}).get('holder_count') or 'UNAVAILABLE'}",
        f"CMC Rank: {cmc.get('cmc_rank') or 'UNAVAILABLE (not on CMC or key unset)'}",
        f"Circulating / Total Supply: {cmc.get('circulating_supply') or 'UNAVAILABLE'} / {cmc.get('total_supply') or 'UNAVAILABLE'}",
        f"DexScreener URL: {dex.get('url') or 'UNAVAILABLE'}",
        f"Bubblemaps URL: {build_bubblemaps_url(report.get('chain'), report.get('address', '')) or 'UNAVAILABLE'}",
        f"Website: {dex.get('website') or 'UNAVAILABLE'}",
        f"X (Twitter): {dex.get('twitter') or 'UNAVAILABLE'}",
        f"Telegram: {dex.get('telegram') or 'UNAVAILABLE'}",
        "",
        "RED FLAGS:",
    ]
    if report["red_flags"]:
        for rf in report["red_flags"]:
            lines.append(f"- {rf}")
    else:
        lines.append("- None triggered by basic automated checks (still DYOR).")

    if report["signals"]:
        lines.append("")
        lines.append("NOTABLE SIGNALS:")
        for s in report["signals"]:
            lines.append(f"- {s}")

    if report.get("comparison"):
        comp = report["comparison"]
        lines.append("")
        lines.append("PREVIOUS INVESTIGATION RECEIPTS (USER CHECKED THIS TOKEN BEFORE):")
        lines.append(f"- Last checked: {comp.get('previous_timestamp')}")
        lines.append(f"- Price change since last check: {fmt_pct(comp.get('price_delta_pct'))}")
        lines.append(f"- Liquidity change since last check: {fmt_pct(comp.get('liquidity_delta_pct'))}")

    return "\n".join(lines)
