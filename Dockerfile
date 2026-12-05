FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --upgrade pip==26.2.0 \
    && python -m pip install --no-cache-dir -r requirements.txt
COPY . .
ADD --checksum=sha256:63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179 https://www.apple.com/certificateauthority/AppleRootCA-G3.cer /opt/zova/apple-roots/AppleRootCA-G3.cer
ENV APPLE_ROOT_CERT_DIR=/opt/zova/apple-roots
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-10000}"]
