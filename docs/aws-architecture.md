# SubGen AWS Architecture Flow

This document outlines the step-by-step lifecycle of a subtitle generation job when the project is deployed in **AWS mode**, from the moment a file is uploaded to the moment the `.srt` is downloaded.

## Full Forms of AWS Tools Used

*   **S3 (Amazon Simple Storage Service)**: Used as the primary object storage for holding the raw video files and the resulting `.srt` subtitle files.
*   **DynamoDB**: A fully managed NoSQL database service used to store the metadata, engine settings, and live progress state of every job. 
*   **SQS (Amazon Simple Queue Service)**: A distributed message queuing service used to decouple the web API from the heavy processing workers, ensuring jobs are reliably distributed and retried if a worker crashes.
*   **ECR (Amazon Elastic Container Registry)**: Where the Docker container images for the API and Workers are pushed and stored.
*   **ECS (Amazon Elastic Container Service)**: The orchestration service that runs and autoscales the Docker containers for the stateless API and the worker fleet. 
*   **ALB (Application Load Balancer)**: Sits in front of the ECS containers to distribute incoming web traffic evenly across multiple instances of the FastAPI backend.

---

## The Lifecycle Phases

### 1. The Upload Phase (Bypassing the API)
1. **Job Initialization**: A video is dropped into the Next.js frontend. The frontend sends a lightweight `POST /api/uploads` request to the backend with the filename and chosen AI engine.
2. **State & URL Generation**: The FastAPI backend creates a new job record in **DynamoDB** with the status `AWAITING_UPLOAD`. It then asks **S3** to generate a securely signed, temporary upload link (a Presigned PUT URL) and returns this URL to the browser.
3. **Direct-to-Cloud Upload**: The browser uploads the massive video file *directly* to the **S3** bucket using that presigned URL. This prevents the API server's memory and bandwidth from being choked by large file transfers.
4. **Queueing**: Once the browser finishes the upload, it calls `POST /api/jobs/{id}/start` on the backend. The backend updates the job's state to `QUEUED` in **DynamoDB** and drops a message containing the Job ID and your API key into an **SQS** queue.

### 2. The Processing Phase
5. **Worker Pickup**: A separate fleet of backend worker containers is constantly long-polling the **SQS** queue. An available worker pulls the message off the queue.
6. **Video Download**: The worker downloads the video from the **S3** bucket to its own local temporary disk space.
7. **Extraction & Chunking**: The worker runs `ffmpeg` locally to strip the audio into a `.wav` file and slice it into 60-second `.flac` chunks. It updates `chunks_total` and sets the status to `TRANSCRIBING` in **DynamoDB**.
8. **Transcription Loop**: The worker begins sending chunks one by one to the chosen AI engine (Gemini/Claude/Whisper). 
9. **Progressive Saving**: As soon as a chunk is successfully transcribed, the worker immediately updates the partial `.srt` file in **S3** and updates its completion progress in **DynamoDB**. 
10. **Live UI Updates**: During this time, the browser is periodically polling the backend (`GET /api/jobs`), which reads the live progress from **DynamoDB** to animate the progress bar.

### 3. The Download Phase
11. **Requesting the File**: The user clicks "Download .srt" (even while the job is partially complete). The browser hits `GET /api/jobs/{id}/srt`.
12. **Presigned Download**: The backend does not serve the file directly. Instead, it generates an **S3** Presigned GET URL and responds with an HTTP `307 Redirect`.
13. **Direct Delivery**: The browser automatically follows the redirect and securely downloads the `.srt` file directly from the **S3** bucket.
14. **Cleanup**: Once the worker successfully finishes transcribing the final chunk, it deletes the source video from **S3** to save storage costs, leaving only the `.srt` behind.

---

## Flow Diagram

```mermaid
sequenceDiagram
    participant B as Browser (Frontend)
    participant A as API (FastAPI)
    participant D as DynamoDB
    participant S3 as Amazon S3
    participant Q as SQS Queue
    participant W as Worker (ECS)
    participant E as AI Engine

    rect rgb(240, 248, 255)
    note right of B: Phase 1: Upload (Bypassing API)
    B->>A: POST /api/uploads (filename, engine)
    A->>D: Create Job (Status: AWAITING_UPLOAD)
    A->>S3: Generate Presigned PUT URL
    S3-->>A: Return URL
    A-->>B: Return Presigned URL & Job ID
    B->>S3: PUT Video File (Direct Upload)
    S3-->>B: Upload Complete
    B->>A: POST /api/jobs/{id}/start
    A->>D: Update Job (Status: QUEUED)
    A->>Q: Publish Job Message
    A-->>B: Job Started
    end

    rect rgb(255, 240, 245)
    note right of B: Phase 2: Processing
    Q->>W: Deliver Job Message
    W->>S3: Download Video File
    S3-->>W: Video Bytes
    W->>W: Extract & Chunk Audio (ffmpeg)
    W->>D: Update Job (Status: TRANSCRIBING)
    
    loop Every Audio Chunk
        W->>E: Transcribe Audio Chunk
        E-->>W: Timestamped JSON Segments
        W->>S3: Overwrite Partial .srt
        W->>D: Update Progress (chunks_done++)
    end
    
    B->>A: Poll GET /api/jobs
    A->>D: Fetch Job Status
    D-->>A: Job Progress
    A-->>B: Live UI Updates
    end

    rect rgb(240, 255, 240)
    note right of B: Phase 3: Download & Cleanup
    B->>A: GET /api/jobs/{id}/srt
    A->>S3: Generate Presigned GET URL
    S3-->>A: Return URL
    A-->>B: 307 Redirect to S3 URL
    B->>S3: Download .srt File
    S3-->>B: .srt Bytes
    
    W->>S3: Delete Source Video (Cleanup)
    W->>D: Update Job (Status: DONE)
    end
```
