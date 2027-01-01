# JobPilot API. The web UI has its own image in web/; docker-compose.yml starts both.
FROM python:3.12-slim

# :memory: = a private, temporary tracker per browser. docker-compose.yml sets a real file.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JOBPILOT_DB=:memory:

RUN useradd -m -u 1000 app
WORKDIR /home/app/jobpilot

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app jobpilot/ jobpilot/

USER app
EXPOSE 8000
HEALTHCHECK --interval=5s --retries=10 CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"
CMD ["uvicorn", "jobpilot.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
