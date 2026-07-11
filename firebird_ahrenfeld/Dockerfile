# Multi-stage: copy the Firebird 5 client library from the official image
# (firebird-driver is a thin wrapper around libfbclient — it doesn't work
# without it). Mirrors Sven_ssbi/self-service-bi/ssbi_ahrenfeld/backend/Dockerfile.
FROM jacobalberty/firebird:v5 AS firebird_libs

FROM python:3.11-slim
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libtommath1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=firebird_libs /usr/lib/x86_64-linux-gnu/libfbclient.so.2 \
                           /usr/lib/x86_64-linux-gnu/libfbclient.so.2
COPY --from=firebird_libs /usr/lib/x86_64-linux-gnu/libfbclient.so.5.0.0 \
                           /usr/lib/x86_64-linux-gnu/libfbclient.so.5.0.0
RUN ln -sf /usr/lib/x86_64-linux-gnu/libfbclient.so.2 \
           /usr/lib/x86_64-linux-gnu/libfbclient.so && \
    ldconfig

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY schema.sql generate_data.py ./

CMD ["python", "generate_data.py"]
