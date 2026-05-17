# Use the official Python image as the base
FROM nvidia/cuda:12.9.1-cudnn-devel-ubuntu22.04
ARG DEBIAN_FRONTEND=noninteractive
# Set the working directory in the container
WORKDIR /app

# Copy the application code to the container
COPY . /app

# Install system dependencies for Graphviz + the docker CLI (the Ahrenfeld
# PM perspectives shell out to `docker exec firebird_db isql` via the
# mounted /var/run/docker.sock).
RUN apt-get update && apt-get install -y \
    sqlite3 \
    libsqlite3-dev \
    python3 python3-venv python3-dev python3-pip \
    graphviz \
    libgraphviz-dev \
    build-essential \
    docker.io \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install pipenv for virtual environment management (optional if used in the project)
RUN python3 -m pip install --upgrade pip setuptools wheel

# Install Python dependencies
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Expose the FastAPI server port (default is 8000)
EXPOSE 7000

# Command to run the FastAPI server
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7000", "--reload"]