# Gen Z AI Token Analysis Bot (Telegram)

A conversational Gen Z crypto research agent for Telegram with:
- **Dual Market Intelligence**: CoinMarketCap + DexScreener cross-referenced by a deterministic Python risk engine (zero hallucinated numbers).
- **Stateful Gen Z Personality**: Energy system, sleeping mechanic (3 wake-up attempts), Two-Request Rule, adaptive moods, and `/lockin` quant mode.
- **Persistent SQLite Memory**: Remembers conversation history, user state, and past token investigations (with automatic then-vs-now comparisons).
- **100% Pure Python**: Built specifically to run smoothly on Android/Termux with zero Rust/C compilation headaches.

## Quick Start (Termux)

1. Unzip into your project folder:
   ```bash
   unzip -o crypto-bot.zip -d ~/crypto-bot
   cd ~/crypto-bot
   ```
2. Activate your virtual environment and install dependencies:
   ```bash
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```
3. Configure your `.env` file:
   ```bash
   cp .env.example .env
   nano .env
   ```
4. Run the bot:
   ```bash
   python -m bot.main
   ```

## Commands
- `/start` — Wake up / intro
- `/lockin` — Toggle serious quant mode (no sleeping, no pushback)
- `/status` — View bot energy, mood, lock-in status, and memory stats
- `/history` — View your recently investigated tokens
- `/demo sleep` | `/demo tired` | `/demo wake` — Trigger personality states on cue for hackathon demos
- `/help` — Show commands
