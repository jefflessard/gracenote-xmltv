# Multi-stage Dockerfile for gracenote-xmltv
# Stage 1: Builder
FROM python:3.11-slim AS builder

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --user --no-cache-dir -r requirements.txt

# Stage 2: Runtime
FROM python:3.11-slim

WORKDIR /app

# Copy Python dependencies from builder
COPY --from=builder /root/.local /root/.local

# Copy application
COPY main.py .
COPY workflows.py .
COPY api_client.py .
COPY xmltv_converter.py .
COPY gracenote_etsi_mapping.py .
COPY docker-entrypoint.sh .

# Make entrypoint executable
RUN chmod +x docker-entrypoint.sh

# Set PATH to use local pip packages
ENV PATH=/root/.local/bin:$PATH
ENV PYTHONUNBUFFERED=1

# Volume for config and output
VOLUME ["/config", "/output"]

# Use entrypoint script
ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["--help"]
