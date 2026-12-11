# Fikra (فكرة)

A Telegram bot that posts **one simple fact every hour**: AI, programming, how
technology works, and general knowledge. It's written in easy Arabic for
everyone, not only technical people. Each fact has a clear title, so anyone who
wants more can simply search for it.

- The fact is written by Gemini (free tier).
- It takes turns through the topics in `config.toml` and never repeats a title
  (history is kept in `data/history.json`).
- Quiet hours: no messages from 23:00 to 08:00 (change them in `config.toml`).

Standard library only, Python 3.11+.

## 1. Setup (once)

```powershell
cd "path\to\fikra_bot"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
copy .env.example .env      # then fill in .env
```

### Create the bot and the channel

1. In Telegram, open **@BotFather**, then `/newbot`, and choose a name (e.g. "فكرة كل ساعة").
   Put the token in `.env` as `TELEGRAM_BOT_TOKEN`.
2. Create a **channel** (Telegram, then New Channel). Add your bot to it as an **admin**
   with "Post messages" permission.
3. Put the channel in `.env` as `TELEGRAM_CHAT_ID`:
   - Public channel: `@channel_username`
   - Private channel: post anything in it, run `python main.py telegram-chat-id`,
     and copy the number that starts with `-100`.
4. `GEMINI_API_KEY`: the same key as Judy_Abbot works.

## 2. Commands

| Command | What it does |
|---|---|
| `python main.py preview` | Write one fact and print it. **Sends and saves nothing.** |
| `python main.py telegram-test` | Check the bot token |
| `python main.py telegram-chat-id` | Show chat/channel ids the bot can see |
| `python main.py send` | Send one fact now (ignores quiet hours) |
| `python main.py run` | What the hourly schedule runs: sends unless it's quiet hours |
| `python main.py history` | Last 20 facts sent |
| `python -m unittest discover -s tests -t .` | Run the tests (no internet needed) |

## 3a. Run every hour on this computer

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1
```

This works **only while the computer is on and you are logged in**. To remove it:
`scripts\uninstall_schedule.ps1`.

## 3b. Run it 24/7 for free: GitHub Actions (recommended)

GitHub runs the bot on its own servers every hour, for free. Your computer can be off.
The file `.github/workflows/hourly.yml` is already set up.

1. Create a free account on github.com, then **New repository**, name it `fikra_bot`,
   and choose **Private**.
2. Upload this folder to it. Use GitHub Desktop, or the website's "uploading an
   existing file", or `git push`. **Do not upload `.env`** (`.gitignore` already
   keeps it out).
3. In the repository, go to **Settings, then Secrets and variables, then Actions, then New repository secret**,
   and add:
   `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GEMINI_API_KEY`.
4. In `config.toml` set your time zone, e.g. `timezone = "Asia/Amman"`, because GitHub's servers run on UTC.
5. Go to the **Actions** tab, then **Hourly fact**, then **Run workflow** for a first test. You should get a
   message in the channel within a minute.

After that it runs by itself every hour. Good to know:
- **Cost:** private repositories get 2,000 free minutes a month. Each run takes
  about 1 minute, so roughly 720 minutes a month. That's well inside the limit.
  (Public repositories are unlimited.)
- GitHub sometimes starts hourly jobs **a few minutes late**. That's normal.
- After each fact, the workflow saves `data/history.json` back to the repository,
  so it remembers what it already posted.
- **Don't run both** the Windows schedule and GitHub at the same time, or you'll get double messages.
  If you switch to GitHub, run `scripts\uninstall_schedule.ps1`.

Other free options: Oracle Cloud "Always Free" VM (a full Linux server, takes
more setup); PythonAnywhere free (only one scheduled task per day, not enough here).

## Files

```
main.py               commands
config.toml           topics, quiet hours, time zone, AI model
fikra/writer.py       the instructions to Gemini (style, length, accuracy)
fikra/app.py          one hourly step + message format
fikra/history.py      what was already sent
fikra/telegram.py     Telegram client (from Judy_Abbot)
fikra/gemini.py       Gemini client (from Judy_Abbot)
```
