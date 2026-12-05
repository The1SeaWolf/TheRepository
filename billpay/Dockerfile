# Image version must match the playwright pin in requirements.txt
FROM mcr.microsoft.com/playwright/python:v1.49.0-noble
ENV PYTHONUNBUFFERED=1 BILLS_DIR=/bills STATE_DIR=/state
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY billpay billpay
COPY billers.yaml .
CMD ["python", "-m", "billpay", "serve"]
