FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-dejavu-core \
    libass9 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
ENV PYTHONUNBUFFERED=1
ENV TZ=Asia/Kolkata

ENTRYPOINT ["python", "-u", "-m", "story_automator"]
CMD ["daily-run", "--profile-file", "channel/channel_profile.json", "--queue-file", "channel/topics_queue.json", "--history-file", "channel/published_history.json", "--config", "config.example.json", "--out", "output", "--credentials-dir", "credentials"]
