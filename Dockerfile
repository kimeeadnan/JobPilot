# JobPilot Streamlit app. Works locally and on Hugging Face Spaces (Docker SDK).
#   docker build -t jobpilot .
#   docker run -p 8501:8501 -e GEMINI_API_KEY=... jobpilot
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JOBPILOT_DB=/tmp/jobpilot.db

# Hugging Face Spaces runs containers as uid 1000.
RUN useradd -m -u 1000 app
WORKDIR /home/app/jobpilot

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app jobpilot/ jobpilot/
COPY --chown=app app.py .

USER app
EXPOSE 8501
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"
CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]
