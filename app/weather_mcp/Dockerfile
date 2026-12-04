FROM python:3.15.2-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 MCP_HOST=0.0.0.0
WORKDIR /app

RUN pip install --no-cache-dir "mcp>=1.24,<2" "httpx>=0.28,<1"
COPY app/weather_mcp/server.py ./server.py

EXPOSE 8080
CMD ["python", "server.py", "--transport", "streamable-http"]
