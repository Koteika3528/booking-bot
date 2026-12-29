FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DB_PATH=/data/booking.db
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot bot

# The volume takes the owner of this folder, so the bot can write there without being root.
RUN useradd --uid 10001 --no-create-home bot && install -d -o bot -g bot /data
USER bot
VOLUME /data

CMD ["python", "-m", "bot"]
