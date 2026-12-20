FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    ROBOROCK_VOICE_DATA_DIR=/data ROBOROCK_VOICE_SETS_DIR=/voice-sets
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /data /voice-sets
EXPOSE 8090
CMD ["python", "voice_service.py", "--host", "0.0.0.0", "--port", "8090"]
