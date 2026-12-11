# Fikra (فكرة عالطاير 🚀)

A Telegram bot that posts **one fact every 2 hours** about technology and AI: how the
devices, apps, AI and machines around us work, and the stories and names behind them.
Written in easy Arabic for curious, cultured readers, not specialists.

Channel: [t.me/FikraBilSaaa](https://t.me/FikraBilSaaa)

## How one post is made

1. **Topic:** the bot takes turns through the topics in `config.toml`, for example
   "من أين جاء الاسم؟", "كيف يعمل موبايلك؟" or "خرافة أم حقيقة؟".
2. **Write:** a light Gemini model (`writer_models`, tried in order) writes the fact. It also names
   the English Wikipedia articles that confirm it.
3. **Fact-check:** the bot downloads those articles from Wikipedia (free, no key).
   A strong model (`checker_models`, tried in order) then compares the post with them claim by
   claim, and must quote the source for each claim. The checker either:
   - **ok:** sends the post as written
   - **fixed:** corrects small errors and sends the corrected text
   - **reject:** writes a new fact; after a second reject, skips this slot
4. **Nothing unchecked is posted.** If Wikipedia or the checker model is unavailable
   (busy, or the daily free quota is used up), that slot is skipped.
5. The title is saved in `data/history.json` so it is never repeated.

Quiet hours: no posts from 23:00 to 08:00 (`config.toml`, time zone `Asia/Dubai`).

### Free-tier limits (why every 2 hours)

Gemini's free tier limits each model per day; `gemini-3.8-flash` allows only
**20 requests a day**. That's why the strong model is used only for checking, and why
posting is every 2 hours (8 posts a day). Backup checker models have their own quotas.
Use a Gemini key **of its own** for Fikra (AI Studio → Create API key → *in new project*),
because every project has its own quota.

Standard library only, Python 3.11+.

## Commands

| Command | What it does |
|---|---|
| `python main.py preview` | Write and fact-check one fact and print it. **Sends and saves nothing.** |
| `python main.py telegram-test` | Check the bot token |
| `python main.py telegram-chat-id` | Show chat/channel ids the bot can see |
| `python main.py send` | Send one fact now (ignores quiet hours) |
| `python main.py run` | What the schedule runs: sends unless it's quiet hours |
| `python main.py history` | Last 20 facts sent |
| `python -m unittest discover -s tests -t .` | Run the tests (no internet needed) |

Settings live in `.env` (secrets, see `.env.example`) and `config.toml` (topics,
quiet hours, time zone, models).

## Where it runs: GitHub Actions (free, 24/7)

The repository [YolaMershed/fikra_bot](https://github.com/YolaMershed/fikra_bot) is
**public**, because Actions are free and unlimited for public repositories. The keys are
safe in **Settings → Secrets and variables → Actions**: `TELEGRAM_BOT_TOKEN`,
`TELEGRAM_CHAT_ID`, `GEMINI_API_KEY`.

- `.github/workflows/hourly.yml` runs every 2 hours at :17 UTC (8:17, 10:17 … 22:17 in Dubai).
  GitHub sometimes starts a few minutes late.
- After each post, the workflow commits `data/history.json` back to the repository.
- To test now: **Actions → Fact every 2 hours → Run workflow**.
- GitHub turns off scheduled workflows in a public repository after 60 days without
  activity. The history commits count as activity, but if it ever stops, open
  **Actions** and click **Enable workflow**.
- Changes made on this computer (topics, settings) only take effect after they are pushed.
- Don't also run it on this computer, or posts will double.

### Alternative: this computer

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1
```

This runs every 2 hours, but only while the computer is on. To remove it, run
`scripts\uninstall_schedule.ps1`.

## Files

```
main.py               commands
config.toml           topics, quiet hours, time zone, AI models
fikra/writer.py       instructions to the writer model (style, length, sources)
fikra/checker.py      Wikipedia download + fact-check
fikra/app.py          one posting step: topic -> write -> check -> message
fikra/history.py      what was already sent
fikra/telegram.py     Telegram client
fikra/gemini.py       Gemini client
```
