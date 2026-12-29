# Telegram booking bot

English · [Русский](README.ru.md)

Clients pick a service, a day and a time on their own, and you see every booking in the same Telegram. The bot never gives one slot to two people and reminds clients about the visit. It fits a barber, a small studio or an office: any place with a single schedule.

> This is a demo project. The salon, its services and prices are made up. The bot speaks Russian; every phrase lives in one file, `bot/texts.py`.

![A client books a visit, the admin gets a notice and opens the admin section](docs/dialog.png)

*Texts and buttons come from the running bot, the chat window around them is drawn.*

## What it does

**Clients**
- book in a few taps and see only the time that is free;
- leave a name and a phone once;
- move or cancel a booking themselves, up to a deadline you set;
- get reminders a day and two hours before the visit.

**The admin**, right in the bot with `/admin`
- hears at once about new, moved and cancelled bookings;
- looks through bookings by day, moves and cancels them, and the client is told;
- books people who called or walked in;
- edits services, prices, working hours with breaks, and days off;
- finds out when a reminder did not reach a client who has blocked the bot.

## Start in three steps

You need [Docker](https://docs.docker.com/get-started/get-docker/) on a machine that stays on.

1. Create a bot with [@BotFather](https://t.me/BotFather) (`/newbot`) and copy the token.
2. Copy `.env.example` to `.env` and put the token into `BOT_TOKEN`.
3. Run `docker compose up -d --build`

To become the admin, send `/id` to the bot, put the number into `ADMIN_IDS` and repeat step 3. Then open `/admin` and replace the sample services and hours with your own.

The business name, time zone, currency and all deadlines are in `.env`.

## Data

Names, phones and bookings stay in one SQLite file in a Docker volume on your server. To back it up:

```sh
docker compose stop
docker compose cp bot:/data/booking.db backup.db
docker compose start
```

To restore it:

```sh
docker compose stop
docker compose cp backup.db bot:/data/booking.db
docker compose run --rm --user root bot chown bot /data/booking.db
docker compose start
```

`docker compose down -v` deletes the volume with all bookings; without `-v` they stay.

## Not included

Several specialists with separate schedules, payments, Google Calendar or CRM sync, and reminders for clients the admin booked by hand (a bot cannot write first to someone who never opened it).

## For developers

Python 3.12+, aiogram 3, SQLite.

```sh
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest && ruff check . && mypy
```

Without Docker, run `python -m bot`; it reads `.env`.

- **One slot, two people.** Overlaps are checked in the same SQL statement that creates or moves a booking.
- **Old buttons.** Buttons carry ids only, and the data is read again on every press.
- **Time.** UTC in the database, the time zone of the business on screen, clock changes included.
- **Reminders.** Each one is claimed in the database before it is sent, so a restart does not repeat it. Network failures are retried; a duplicate is possible only if Telegram delivered a message and the reply was lost.
- **Access.** The admin check sits on the whole admin router. The bot ignores groups, where everyone would see the phones.
- **Restart.** An unfinished answer (a name, a price) is kept in memory and has to be started again. Bookings and settings stay.

Author: koteika3528, Telegram [@kotik3528](https://t.me/kotik3528). License: [MIT](LICENSE).
