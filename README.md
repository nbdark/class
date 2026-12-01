# Class Videos site

## Run karana widiha
1. Python 3.10+ install karanna (Windows: "Add python.exe to PATH" tick karanna).
2. Me folder eke terminal ekak open karala:  `pip install -r requirements.txt`
3. `python app.py`
4. Site: http://localhost:5000   Admin: http://localhost:5000/admin  (password: nurath123)

## Telegram bot
1. Telegram eke @BotFather ta gihin `/newbot` -> token eka ganna.
2. `.env.example` eka `.env` kiyala rename karala `BOT_TOKEN=` passe token eka danna.
3. `python app.py` ayeth run karanna.
4. Oyage bot ekata `/login nurath123` evanna. `/help` walin commands balanna.

Video add: video file eka hari YouTube link eka hari bot ekata evanna -> subject -> padama -> title.

**Limit:** samanya Telegram bot ekakata ganna puluwan 20MB wenakam file witharai.
Loku video: web admin panel eken upload karanna, nathnam YouTube (Unlisted) link eka evanna.
(Nathnam self-hosted Telegram Bot API server ekak run karala `.env` eke `TELEGRAM_API=` danna.)

## Internet ekata danna (hosting)
- Python app run karanna puluwan, disk eka maketha nowena host ekak ona (VPS wage).
- `data/` folder eke database saha videos thiyenne. Backup karaganna.
- HTTPS danna. Password eka online yanna kalin amaru ekakata maru karanna (`.env` eke ADMIN_PASSWORD).
- `.env` file eka (bot token) kaatawath denna epa.
