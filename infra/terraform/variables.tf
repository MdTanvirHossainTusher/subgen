variable "region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Name prefix for all resources."
  type        = string
  default     = "subgen"
}

variable "video_retention_days" {
  description = "Auto-delete uploaded videos from S3 after N days (keeps disk/cost down)."
  type        = number
  default     = 1
}

variable "worker_cpu" {
  description = "Fargate CPU units per worker task (1024 = 1 vCPU)."
  type        = number
  default     = 1024
}

variable "worker_memory" {
  description = "Fargate memory (MiB) per worker task."
  type        = number
  default     = 2048
}

variable "worker_min" {
  description = "Minimum number of worker tasks (0 = scale to zero when idle)."
  type        = number
  default     = 0
}

variable "worker_max" {
  description = "Maximum number of worker tasks (each processes many concurrent I/O-bound jobs)."
  type        = number
  default     = 100
}

variable "api_desired_count" {
  description = "Number of stateless API tasks behind the load balancer."
  type        = number
  default     = 2
}
