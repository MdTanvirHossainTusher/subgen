output "api_url" {
  description = "Public URL of the SubGen API (point the frontend's BACKEND_URL here)."
  value       = "http://${aws_lb.api.dns_name}"
}

output "s3_bucket" {
  value = aws_s3_bucket.media.id
}

output "dynamodb_table" {
  value = aws_dynamodb_table.jobs.name
}

output "sqs_queue_url" {
  value = aws_sqs_queue.jobs.url
}

output "ecr_api_repo" {
  description = "Push the API image here."
  value       = aws_ecr_repository.api.repository_url
}

output "ecr_worker_repo" {
  description = "Push the worker image here (same Dockerfile, command overridden)."
  value       = aws_ecr_repository.worker.repository_url
}
