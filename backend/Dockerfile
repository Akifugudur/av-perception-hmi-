FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY study_api.py .
ENV STUDY_DB=/data/study.sqlite3
VOLUME /data
EXPOSE 8000
# --no-access-log: uvicorn would otherwise log every client IP address.
# No --proxy-headers / --forwarded-allow-ips: X-Forwarded-For is ignored as well.
CMD ["uvicorn", "study_api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
