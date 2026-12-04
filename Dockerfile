FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN useradd --create-home --uid 1000 app

WORKDIR /app
COPY aggregator.py ./
COPY ad_aggregator/ ad_aggregator/

USER app
ENTRYPOINT ["python", "aggregator.py"]
CMD ["--help"]
