import random
import time
from typing import Any, Dict, Tuple
from bot.brain.memory import update_user

MOODS = ["chill", "groggy", "sarcastic", "unbothered", "hyperfocused"]

INSIST_KEYWORDS = (
    "do it", "just do", "please", "pls", "plz", "bro", "come on",
    "cmon", "analyze", "scan", "check", "hurry", "stop playing", "now", "fine",
)


async def refresh_energy(user: Dict[str, Any]) -> Dict[str, Any]:
    '''Regenerate energy passively over time (approx +10 energy per 5 minutes).'''
    now = time.time()
    last = user.get("last_active") or now
    elapsed_mins = max(0.0, (now - last) / 60.0)
    regen = int(elapsed_mins * 2)

    energy = min(100, (user.get("energy") or 80) + regen)
    mood = user.get("mood") or "chill"
    if energy >= 70 and mood == "groggy":
        mood = "chill"

    user["energy"] = energy
    user["mood"] = mood
    user["last_active"] = now
    await update_user(user["user_id"], energy=energy, mood=mood, last_active=now)
    return user


async def handle_sleep_check(user: Dict[str, Any]) -> Tuple[bool, str]:
    '''
    If the bot is sleeping (and not in Lock-In Mode), require 3 wake-up attempts.
    Returns (still_sleeping, reply_text).
    '''
    if user.get("lock_in_mode") or not user.get("is_sleeping"):
        return False, ""

    attempts = (user.get("wake_attempts") or 0) + 1
    if attempts == 1:
        await update_user(user["user_id"], wake_attempts=1)
        return True, "..."
    elif attempts == 2:
        await update_user(user["user_id"], wake_attempts=2)
        return True, "zzz... 😴"
    else:
        await update_user(
            user["user_id"],
            is_sleeping=0,
            wake_attempts=0,
            energy=60,
            mood="groggy",
        )
        return False, "WHAT?! I'M AWAKE. BRO YOU DID NOT NEED TO SPAM ME LIKE THAT 😭 what do you want?"


def should_trigger_two_request_rule(user: Dict[str, Any]) -> bool:
    '''
    Decide whether to playfully push back once before running a token analysis.
    Never triggers in Lock-In Mode or if a pending CA already exists.
    '''
    if user.get("lock_in_mode") or user.get("pending_ca"):
        return False

    energy = user.get("energy", 80)
    if energy <= 35:
        return random.random() < 0.70
    elif energy <= 65:
        return random.random() < 0.35
    return random.random() < 0.15


def user_is_insisting(text: str) -> bool:
    low = text.lower().strip()
    return any(k in low for k in INSIST_KEYWORDS) or len(low) <= 20


async def drain_energy_after_research(user: Dict[str, Any]) -> Dict[str, Any]:
    '''Drain energy after doing heavy token research; may fall asleep if exhausted.'''
    if user.get("lock_in_mode"):
        return user

    new_energy = max(0, (user.get("energy") or 80) - random.randint(18, 28))
    is_sleeping = 1 if new_energy <= 15 and random.random() < 0.65 else 0
    new_mood = "sleeping" if is_sleeping else ("groggy" if new_energy < 35 else random.choice(MOODS[:4]))

    await update_user(
        user["user_id"],
        energy=new_energy,
        mood=new_mood,
        is_sleeping=is_sleeping,
        wake_attempts=0,
    )
    user["energy"] = new_energy
    user["mood"] = new_mood
    user["is_sleeping"] = is_sleeping
    return user
