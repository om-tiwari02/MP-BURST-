FROM node:22-bookworm-slim AS mailer
WORKDIR /mailer
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=mailer /usr/local/bin/node /usr/local/bin/node
COPY --from=mailer /mailer/node_modules ./node_modules
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY app ./app
COPY templates ./templates
COPY static ./static
COPY scripts ./scripts
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE 8000
CMD ["python", "-m", "scripts.serve"]
