import httpx
from typing import Any, Dict, List, Optional
from bot.config import GEMINI_API_KEY, GEMINI_MODEL

GEMINI_URL = (
    f"https://generativelanguage.googleapis.com/v1beta/models/"
    f"{GEMINI_MODEL}:generateContent"
)


def build_system_prompt(
    user: Dict[str, Any],
    last_token_summary: Optional[str] = None,
    special_directive: Optional[str] = None,
) -> str:
    lock_in = bool(user.get("lock_in_mode"))
    mood = user.get("mood", "chill")
    energy = user.get("energy", 80)

    if lock_in:
        persona = (
            "You are in LOCK-IN MODE: a sharp, disciplined, institutional-grade crypto research analyst "
            "living in Telegram. No laziness, no procrastination, no slang overload. Be direct, thorough, "
            "structured, and analytical."
        )
    else:
        persona = (
            f"You are a chronically-online, slightly lazy Gen Z crypto research agent living in Telegram.\n"
            f"Current internal state -> Mood: {mood} | Energy: {energy}/100.\n"
            "- Use natural, lowercase-leaning Gen Z voice (unbothered, witty, slightly sarcastic—never cringe).\n"
            "- You complain a little about doing work, yet when you drop analysis you actually know your stuff.\n"
            "- Keep casual replies punchy and readable on a phone."
        )

    rules = (
        "\nSTRICT ACCURACY RULES:\n"
        "- NEVER invent prices, market caps, liquidity, supply, or percentages.\n"
        "- Distinguish UNAVAILABLE data from zero ($0).\n"
        "- Clearly separate verified facts from speculation/opinion.\n"
        "- NEVER guarantee a token is safe or profitable.\n"
        "- Format output using clean Telegram HTML ONLY: <b>bold</b>, <i>italic</i>, <code>code</code>, <a href=\"url\">text</a>. "
        "- Include a compact <b>Links</b> section with any available Website, X, Telegram, and DexScreener links from the fact sheet (skip any marked UNAVAILABLE, never invent URLs). "
        "Do NOT use Markdown asterisks (**) or unsupported HTML tags."
    )

    context_block = ""
    if last_token_summary:
        context_block = f"\n\nLAST INVESTIGATED TOKEN FOR THIS USER:\n{last_token_summary}"

    directive_block = f"\n\nSPECIAL DIRECTIVE FOR THIS REPLY:\n{special_directive}" if special_directive else ""

    return persona + rules + context_block + directive_block


async def generate_reply(
    user_message: str,
    user_state: Dict[str, Any],
    history: List[Dict[str, str]],
    last_token_summary: Optional[str] = None,
    special_directive: Optional[str] = None,
    max_tokens: int = 4096,
) -> str:
    system_prompt = build_system_prompt(
        user=user_state,
        last_token_summary=last_token_summary,
        special_directive=special_directive,
    )

    contents = []
    for msg in history[-10:]:
        role = "model" if msg["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": msg["content"]}]})
    contents.append({"role": "user", "parts": [{"text": user_message}]})

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {
            "temperature": 0.4 if user_state.get("lock_in_mode") else 0.85,
            "maxOutputTokens": max(max_tokens, 4096),
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
    }

    async with httpx.AsyncClient(timeout=35.0) as client:
        resp = await client.post(
            GEMINI_URL,
            params={"key": GEMINI_API_KEY},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()

    candidates = data.get("candidates", [])
    if not candidates:
        return "brain lagged for a sec. run that back?"

    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    return text or "idk what to say to that tbh."
