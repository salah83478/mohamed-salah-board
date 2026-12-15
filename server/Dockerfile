FROM python:3.11-slim
WORKDIR /app
COPY server/requirements.txt /app/server/requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r /app/server/requirements.txt
COPY . /app
ENV PORT=7860 TTS_CACHE=/app/server/cache BOARD_DATA=/app/server/data \
    TTS_VOICE=ar-EG-SalmaNeural GEMINI_TTS_VOICE=Leda
EXPOSE 7860
CMD ["python3", "server/server.py"]
