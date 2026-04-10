# Discord Auto Moderation Bot

Features included:

- Auto moderation for custom words + common English bad words.
- Invite link moderation.
- Auto mute timeout is always 10 minutes.
- Ticket system with modal forms:
  - General Support
  - Player Report
  - Partnership Request
- Ticket claim system with ticket points.
- `!dmall <message>` command to DM all non-bot members.
- Music commands:
  - `/play <name-or-link>`
  - `/skip`
  - `/stop`
- Emoji command:
  - `/addemoji`

## Setup

1. Install Python 3.10+.
2. Open terminal in this folder.
3. Install dependencies:
   - `python -m pip install -r requirements.txt`
4. Copy `.env.example` to `.env`
5. Put your token in `.env`:
   - `DISCORD_BOT_TOKEN=...`
6. Run:
   - `python bot.py`

## Required Bot Permissions

In your Discord Developer Portal and server role, make sure the bot has:

- Manage Messages
- Moderate Members
- Manage Channels
- Send Messages
- Read Message History
- Manage Emojis and Stickers
- Connect (voice)
- Speak (voice)
- Use Slash Commands

Also enable Privileged Gateway Intents:

- Server Members Intent
- Message Content Intent

## Usage

- Send ticket panel:
  - `/ticketpanel`
- Claim a ticket:
  - `/claimticket`
- Check points:
  - `/ticketpoints`
- Broadcast DM:
  - `!dmall your message here`
- Play music:
  - `/play never gonna give you up`
  - `/play https://www.youtube.com/watch?v=dQw4w9WgXcQ`
