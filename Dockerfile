# UNTESTED: there is no Docker on the development machine (checked 2026-12-07). Written to the same
# commands run.sh uses; build and run it on a machine with Docker before relying on it.
# Build from the project root:  docker build -t hedge-fund-backend .
# Run:                          docker run -p 127.0.0.1:8101:8101 -v hf-data:/app/backend/data hedge-fund-backend
FROM python:3.13-slim
WORKDIR /app/backend
# Pinned versions from requirements.lock, minus the test-only packages (pytest and the packages only pytest needs:
# pluggy, iniconfig, Pygments, packaging; checked with `pip show` Required-by on 2026-12-07).
COPY backend/requirements.lock ./
RUN grep -viE '^(pytest|pluggy|iniconfig|pygments|packaging)==' requirements.lock > requirements.runtime.txt \
 && pip install --no-cache-dir -r requirements.runtime.txt
COPY backend/app ./app
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin app \
 && mkdir -p /app/backend/data && chown app:app /app/backend/data
USER app
ENV PYTHONUNBUFFERED=1
EXPOSE 8101
# Inside a container the server must listen on 0.0.0.0; publish the port on 127.0.0.1 only (see docker run above).
# The Host allow-list accepts 127.0.0.1:8101 and localhost:8101, which is what a browser sends through that mapping.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8101"]
