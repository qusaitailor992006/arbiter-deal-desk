FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY arbiter ./arbiter
COPY tests ./tests
EXPOSE 8001
CMD ["uvicorn", "arbiter.app:app", "--host", "0.0.0.0", "--port", "8001"]
