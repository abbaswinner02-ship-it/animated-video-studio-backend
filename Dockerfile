FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
ENV PYTHONUNBUFFERED=1
EXPOSE 8000 8001
# Default image runs the authenticated Streamable-HTTP MCP server.
# docker-compose overrides this command for the REST gateway service.
CMD ["python", "-m", "backend.mcp_server"]
