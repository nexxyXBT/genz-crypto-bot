import time
import re
import logging
from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import ContextTypes

from bot.brain.llm import generate_reply
from bot.brain.memory import (
    add_message,
    get_investigation_history,
    get_last_investigation,
    get_or_create_user,
    get_recent_messages,
    save_investigation,
    update_user,
)
from bot.brain.personality import (
    drain_energy_after_research,
    handle_sleep_check,
    refresh_energy,
    should_trigger_two_request_rule,
    user_is_insisting,
)
from bot.market.analyzer import analyze_token, format_fact_sheet
from bot.market.detector import extract_contract_address

logger = logging.getLogger(__name__)


async def safe_reply(update: Update, text: str) -> None:
    '''Send HTML message with automatic chunking and plain-text fallback.'''
    chunks = [text[i : i + 3900] for i in range(0, len(text), 3900)] or ["..."]
    for chunk in chunks:
        try:
            await update.message.reply_text(chunk, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
        except Exception:
            await update.message.reply_text(re.sub(r"<[^>]+>", "", chunk), disable_web_page_preview=True)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    await get_or_create_user(user_id)
    await safe_reply(
        update,
        "yo. i'm awake (barely).\n\n"
        "drop a token contract address (EVM or Solana) and i'll pull CoinMarketCap + DexScreener receipts, "
        "flag the sketchy stuff, and actually explain what it means.\n\n"
        "<b>Commands:</b>\n"
        "• /lockin — toggle serious quant mode (no attitude, no naps)\n"
        "• /status — check my energy & mood\n"
        "• /history — tokens we've investigated\n"
        "• /demo — trigger sleep/tired states on cue",
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await start_command(update, context)


async def lockin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    user = await get_or_create_user(user_id)
    new_mode = 0 if user.get("lock_in_mode") else 1
    await update_user(user_id, lock_in_mode=new_mode, is_sleeping=0, wake_attempts=0)

    if new_mode:
        await safe_reply(update, "<b>LOCK-IN MODE: ON.</b>\nNo naps, no pushback. Send a contract address or question.")
    else:
        await safe_reply(update, "lock-in mode off. finally. back to vibing 😴")


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    raw_user = await get_or_create_user(user_id)
    prev_active = raw_user.get("last_active") or 0
    away_seconds = (time.time() - prev_active) if prev_active > 0 else 0
    user = await refresh_energy(raw_user)
    history = await get_investigation_history(user_id, limit=50)

    status_text = (
        f"<b>Agent Status</b>\n"
        f"• Energy: <code>{user['energy']}/100</code>\n"
        f"• Mood: <code>{user['mood']}</code>\n"
        f"• Sleeping: <code>{'YES' if user['is_sleeping'] else 'NO'}</code>\n"
        f"• Lock-In Mode: <code>{'ON' if user['lock_in_mode'] else 'OFF'}</code>\n"
        f"• Tokens Remembered: <code>{len(history)}</code>"
    )
    await safe_reply(update, status_text)


async def history_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    rows = await get_investigation_history(user_id, limit=8)
    if not rows:
        await safe_reply(update, "we haven't scanned any tokens yet. drop a contract address first.")
        return

    lines = ["<b>Recent Investigations</b>"]
    for r in rows:
        price = f"${r['price_usd']:.6f}" if r.get("price_usd") else "N/A"
        lines.append(
            f"• <b>{r.get('symbol') or '???'}</b> ({r.get('chain') or '?'}) — {price}\n"
            f"  <code>{r['contract_address']}</code> <i>({r['created_at']})</i>"
        )
    await safe_reply(update, "\n".join(lines))


async def demo_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    '''Hackathon demo helper: /demo sleep | /demo tired | /demo wake'''
    user_id = update.effective_user.id
    await get_or_create_user(user_id)
    arg = (context.args[0].lower() if context.args else "").strip()

    if arg == "sleep":
        await update_user(user_id, is_sleeping=1, wake_attempts=0, lock_in_mode=0, energy=10, mood="sleeping")
        await safe_reply(update, "<i>[demo] agent is now asleep. try messaging it 3 times to wake it up.</i>")
    elif arg == "tired":
        await update_user(user_id, is_sleeping=0, lock_in_mode=0, energy=20, mood="groggy")
        await safe_reply(update, "<i>[demo] agent energy set to 20/100 (high chance of Two-Request Rule).</i>")
    elif arg == "wake":
        await update_user(user_id, is_sleeping=0, wake_attempts=0, energy=90, mood="chill")
        await safe_reply(update, "<i>[demo] agent is wide awake (90/100 energy).</i>")
    else:
        await safe_reply(update, "Usage: <code>/demo sleep</code>, <code>/demo tired</code>, or <code>/demo wake</code>")



def _build_links_html(report: dict) -> str:
    dex = report.get("dexscreener") or {}
    links = []
    if dex.get("url"):
        links.append(f"• <a href=\"{dex['url']}\">DexScreener</a>")
    bmap_url = None
    chain = (report.get("chain") or "").strip().lower()
    addr = report.get("address") or ""
    slug_map = {
        "solana": "solana", "ethereum": "eth", "eth": "eth",
        "bsc": "bsc", "bnb": "bsc", "bnb chain": "bsc",
        "base": "base", "arbitrum": "arbitrum", "polygon": "polygon",
        "avalanche": "avalanche", "sonic": "sonic", "ton": "ton", "tron": "tron",
    }
    if chain in slug_map and addr:
        fmt_addr = addr if slug_map[chain] == "solana" else addr.lower()
        bmap_url = f"https://app.bubblemaps.io/{slug_map[chain]}/token/{fmt_addr}"
    if bmap_url:
        links.append(f"• <a href=\"{bmap_url}\">Bubblemaps</a>")
    if dex.get("website"):
        links.append(f"• <a href=\"{dex['website']}\">Website</a>")
    if dex.get("twitter"):
        links.append(f"• <a href=\"{dex['twitter']}\">X (Twitter)</a>")
    if dex.get("telegram"):
        links.append(f"• <a href=\"{dex['telegram']}\">Telegram</a>")
    return "<b>Links</b>\n" + "\n".join(links) if links else ""


async def run_token_investigation(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    user: dict,
    address: str,
    chain_hint: str,
    user_text: str,
) -> None:
    user_id = user["user_id"]
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

    prev = await get_last_investigation(user_id, contract_address=address)
    report = await analyze_token(address, chain_hint=chain_hint, previous_report=prev)

    if not report.get("found"):
        await safe_reply(
            update,
            f"checked both CoinMarketCap and DexScreener for <code>{address}</code> and got nothing.\n"
            "double-check the contract address or make sure it actually has a live DEX pool.",
        )
        return

    await save_investigation(user_id, report)
    fact_sheet = format_fact_sheet(report)
    history = await get_recent_messages(user_id, limit=8)

    directive = (
        "Present a clean, readable Telegram HTML token report based STRICTLY on the Verified Fact Sheet below. "
        "Include: (1) a short in-character opener, (2) a clean <b>Core Metrics</b> bullet list, "
        "(3) <b>Red Flags & Reality Check</b>, and (4) a sharp takeaway (mentioning previous receipts if present). "
        "Keep it scannable on mobile.\n\n" + fact_sheet
    )

    reply = await generate_reply(
        user_message=user_text,
        user_state=user,
        history=history,
        special_directive=directive,
        max_tokens=1000,
    )

    await add_message(user_id, "user", user_text)
    await add_message(user_id, "assistant", reply)
    await drain_energy_after_research(user)

    image_url = (report.get("dex") or {}).get("image_url")
    if image_url:
        if len(reply) <= 1000:
            try:
                await update.message.reply_photo(
                    photo=image_url,
                    caption=reply,
                    parse_mode=ParseMode.HTML,
                )
                return
            except Exception as e:
                logger.warning("Photo+caption send failed, falling back to text: %s", e)
        else:
            try:
                header = f"<b>{report['name']} ({report['symbol']})</b> • {report['chain']}"
                await update.message.reply_photo(
                    photo=image_url,
                    caption=header,
                    parse_mode=ParseMode.HTML,
                )
            except Exception as e:
                logger.warning("Token image send failed: %s", e)

    links_html = _build_links_html(report)
    if links_html and "bubblemaps.io" not in reply.lower():
        reply = f"{reply.rstrip()}\n\n{links_html}"

    await safe_reply(update, reply)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return

    user_id = update.effective_user.id
    user_text = update.message.text.strip()
    raw_user = await get_or_create_user(user_id)
    prev_active = raw_user.get("last_active") or 0
    away_seconds = (time.time() - prev_active) if prev_active > 0 else 0
    user = await refresh_energy(raw_user)

    # 1. Check Sleeping Mechanic
    still_sleeping, sleep_reply = await handle_sleep_check(user)
    if still_sleeping:
        await safe_reply(update, sleep_reply)
        return
    elif sleep_reply:
        await safe_reply(update, sleep_reply)
        return

    # 2. Check if user is insisting after a Two-Request Rule pushback
    if user.get("pending_ca") and user_is_insisting(user_text):
        ca = user["pending_ca"]
        hint = user.get("pending_chain_hint") or "unknown"
        await update_user(user_id, pending_ca=None, pending_chain_hint=None)
        await safe_reply(update, "fine. give me a sec... 🙄")
        await run_token_investigation(update, context, user, ca, hint, f"Analyze {ca}")
        return

    # 3. Detect new Contract Address in message
    detected = extract_contract_address(user_text)
    if detected:
        address, chain_hint = detected
        if should_trigger_two_request_rule(user):
            await update_user(user_id, pending_ca=address, pending_chain_hint=chain_hint)
            history = await get_recent_messages(user_id, limit=6)
            pushback = await generate_reply(
                user_message=user_text,
                user_state=user,
                history=history,
                special_directive=(
                    "The user just sent a token contract address to analyze. Playfully complain and refuse ONCE "
                    "(Two-Request Rule) in 1-2 short Gen Z sentences—act comfy/lazy and make them ask one more time. "
                    "Stay 100% in character. NEVER mention fact sheets, live feeds, missing data, or being unable to pull info—you CAN look it up, you are just being lazy right now."
                ),
                max_tokens=150,
            )
            await add_message(user_id, "user", user_text)
            await add_message(user_id, "assistant", pushback)
            await safe_reply(update, pushback)
            return

        await run_token_investigation(update, context, user, address, chain_hint, user_text)
        return

    # 4. Normal conversational AI with persistent memory + last token context
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
    history = await get_recent_messages(user_id, limit=12)
    last_inv = await get_last_investigation(user_id)
    last_summary = format_fact_sheet(last_inv["report"]) if (last_inv and last_inv.get("report")) else None

    return_directive = None
    if history:
        if away_seconds >= 86400:
            days = int(away_seconds // 86400)
            return_directive = (
                f"The user disappeared for {days} day(s) and just popped back up. "
                "Open with a quick, lazy Gen Z reaction (like 'uhhh you again?' or 'back from the dead?') "
                "before naturally replying to their message."
            )
        elif away_seconds >= 3600:
            hours = int(away_seconds // 3600)
            return_directive = (
                f"The user is checking back in after {hours} hour(s) away. "
                "Open with a quick, unbothered Gen Z reaction (like 'uhhh you again' or 'missed me?') "
                "before naturally replying to their message."
            )

    try:
        reply = await generate_reply(
            user_message=user_text,
            user_state=user,
            history=history,
            last_token_summary=last_summary,
            special_directive=return_directive,
        )
        await add_message(user_id, "user", user_text)
        await add_message(user_id, "assistant", reply)
        await safe_reply(update, reply)
    except Exception as e:
        logger.exception("Error generating reply")
        await safe_reply(update, f"uhh my brain hit a wall: <code>{type(e).__name__}</code>")
