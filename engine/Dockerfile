FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY tests ./tests
# Run the settlement scoring and stabilizer regression tests before shipping.
RUN python -m unittest discover -s tests -p "test_settlement_weights.py" -v
EXPOSE 8000
# Railway injects PORT; bind to it so its health check reaches the app.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
