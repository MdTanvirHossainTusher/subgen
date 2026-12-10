# SubGen Deployment & Setup Guide

This guide covers how to deploy the stateless `update-architecture` of SubGen to AWS for production scaling, and how to run it locally for development.

## 1. Deploying to AWS

This updated architecture transitions the application from a single-node monolithic design into a fully stateless, cloud-native, horizontally scalable system built specifically for AWS.

### Architecture Details
- **Storage (Amazon S3):** Videos are uploaded directly to an S3 bucket via presigned URLs, bypassing the API server entirely.
- **Job State (Amazon DynamoDB):** Job progress and status are stored in a NoSQL table.
- **Decoupled Work Processing (Amazon SQS):** The API server drops a job message into an SQS Queue for asynchronous processing.
- **Auto-Scaling Worker Fleet (ECS Fargate):** A fleet of "Worker" containers pulls jobs from SQS to run the heavy `ffmpeg` processing and Gemini API requests, scaling up automatically as the queue grows.
- **Stateless API (ECS Fargate + ALB):** The FastAPI backend runs as a lightweight, stateless service behind an Application Load Balancer (ALB).

### Step-by-Step Deployment

The repository includes a complete Terraform configuration to automatically provision this infrastructure.

**Prerequisites:**
1. Install [Terraform](https://developer.hashicorp.com/terraform/downloads) and [Docker](https://docs.docker.com/get-docker/).
2. Install the [AWS CLI](https://aws.amazon.com/cli/) and configure it (`aws configure`) with Admin permissions.

**1. Provision the Infrastructure**
Navigate to the terraform directory and apply the configuration. This creates the S3 bucket, DynamoDB table, SQS queues, ECR repositories, ECS cluster, Load Balancer, and IAM roles.
```bash
cd infra/terraform
terraform init
terraform apply
```
*(Review the plan output by Terraform and type `yes` to confirm.)*

**2. Build and Push the Docker Images**
Terraform creates two Elastic Container Registry (ECR) repositories (API and Worker). You must build and push the Docker image to AWS.
```bash
# Log Docker into your AWS ECR registry
aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin "$(terraform output -raw ecr_api_repo | cut -d/ -f1)"

# Build the backend image locally
docker build -t "$(terraform output -raw ecr_api_repo):latest" ../../backend

# Push the image to the API repository
docker push "$(terraform output -raw ecr_api_repo):latest"

# Tag the image for the worker and push it to the Worker repository
docker tag "$(terraform output -raw ecr_api_repo):latest" "$(terraform output -raw ecr_worker_repo):latest"
docker push "$(terraform output -raw ecr_worker_repo):latest"
```

**3. Connect the Frontend**
Once the backend is running in AWS, retrieve the ALB URL from Terraform:
```bash
terraform output api_url
```
Use this URL for your Next.js frontend by setting the environment variable `NEXT_PUBLIC_BACKEND_URL` (or `BACKEND_URL`) before deploying your Next.js app.

---

## 2. Running Locally

In local mode (the default), the application bypasses AWS services and uses your local disk and in-memory processing instead, meaning you don't need to configure S3 or DynamoDB to test it.

You can run it in two ways: using **Docker Compose** (the easiest way) or running the **Frontend and Backend manually**.

### Prerequisites
- **Gemini API Key:** You'll need a free Gemini API key from [Google AI Studio](https://aistudio.google.com).
- If running manually: You must have **Python 3.11+**, **Node.js 18+**, and **ffmpeg** installed and available in your PATH.

### Method 1: The Easiest Way (Docker Compose)

If you have Docker installed, the entire environment is already containerized.

1. Navigate to the root of the `subgen` directory.
2. Fill out your API key in the `.env` file (copy from `.env.example`).
3. Spin up the containers:
   ```bash
   docker compose up --build
   ```
   *This will start both the Next.js frontend and the FastAPI backend, and automatically mount a local Docker volume for the `subgen-data` storage.*
4. Open **http://localhost:3000** in your browser.

### Method 2: Running Manually (Without Docker)

If you prefer to run the servers directly on your host machine:

**1. Start the Backend**
Open a terminal and navigate to the backend directory:
```bash
cd backend

# Install python dependencies
pip install -r requirements.txt

# Start the server
uvicorn app.main:app --port 8000
```

**2. Start the Frontend**
Open a **second terminal window** and navigate to the frontend directory:
```bash
cd frontend

# Install Node dependencies
npm install

# Start the Next.js development server
npm run dev
```

**3. Use the App**
- Open **http://localhost:3000** in your browser.
- Drop your movie file onto the page, ensure the API key is provided, and start transcribing.
