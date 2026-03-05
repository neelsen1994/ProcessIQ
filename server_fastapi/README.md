# FastAPI Backend for Process Mining

This repository contains a **FastAPI-based backend** designed for high-performance process mining applications. The server supports uploading structured data, fetching data from S3, and generating process mining visualizations using **pm4py** and **Graphviz**.

---

## Backend Architecture

- **Framework**: [FastAPI](https://fastapi.tiangolo.com/) - High-performance, modern web framework for Python.
- **Language**: Python 3.x.
- **Visualization**: Utilizes **pm4py** and **Graphviz** for process mining visualizations.
- **Logging**: Implements [Loguru](https://github.com/Delgan/loguru) for robust logging and debugging.

---

## API Documentation

### Interactive Swagger UI
The API automatically generates documentation using **Swagger UI**. Access it at:
- **URL**: [http://localhost:8000/docs](http://localhost:8000/docs)

**Features:**
- Interactive exploration and testing of API endpoints.
- Detailed documentation for request/response models, parameters, and response types.

---

## Key Endpoints

### 1. **Upload CSV Files**
- **Endpoint**: `/upload-csv`
- **Method**: `POST`
- **Request**:
  - Expects `multipart/form-data` with one or more CSV files.
- **Response**: Success or error message.

### 2. **Delete CSV File (Specific)**
- **Endpoint: /delete-file**
- **Method: DELETE**
- **Request: Multipart form-data** 
  - Sending the specific CSV filename to delete.
- **Response:** 
  - Success message or error.

### 3. **Delete CSV File (All)**
- **Endpoint: /delete-all**
- **Method: DELETE**
- **Response:** 
  - Success message or error.

### 4. **Process mining with visualization**
- **Endpoint: /pm-visualization**
- **Method: POST**
- **Request: Multipart form-data** 
  - To upload one or more CSV files.
  - Request type of visualization (.png, .svg, .jpg)**
  - Request type of process model (HeurNet, BPMN, DFG, Process Tree etc.)
- **Response:** 
  - Success message or error.
  - Allows the user to download or view the file in a browser

### 5. **Process mining from saved CSV files with visualization**
- **Endpoint: /pmserver-visualization**
- **Method: POST**
- **Request: Multipart form-data**
  - Request type of visualization (.png, .svg, .jpg)
  - Request type of process model (HeurNet, BPMN, DFG, Process Tree etc.)
- **Response:** 
  -Success message or error.
  -Allows the user to download or view the file in a browser

### 6. **Process mining from the MySQL database (simulated) with visualization
- **Endpoint: /pm-db-visualization**
- **Method: POST**
- **Request: Multipart form-data** 
  - Request type of visualization (.png, .svg, .jpg)
  - Request type of process model (HeurNet, BPMN, DFG, Process Tree etc.)
- **Response:** 
  - Success message or error.
  - Allows the user to download or view the file in a browser

---

## Visualization Endpoints

### **Heuristics Miner Visualization**
- **Endpoint**: `/visualize-heuristics`
- **Method**: `POST`
- **Request**:
  - JSON containing the following parameters:
    - **Dependency threshold** (e.g., filter level for connections in the graph).
    - **Event log source** (e.g., CSV file, S3 location, etc.).
- **Response**:
  - Process mining graph visualization in **PNG** or **SVG** format.

---

## Running the Application

1. **Install Docker**:
Follow the official Docker installation guide for your Linux distribution: [Docker Installation Guide](https://docs.docker.com/engine/install/).

2. **Run Docker**: 
   ```bash
   docker build -t <docker-image-name> .     # To create the Docker Image
   docker run -it --rm -p 8000:8000 <docker-image-name>   # To run the Docker container
   ```


