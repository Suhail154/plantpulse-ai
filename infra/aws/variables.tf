variable "aws_region" {
  description = "AWS region for PlantPulse AI."
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  type    = string
  default = "plantpulse"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "public_subnet_cidrs" {
  type    = list(string)
  default = ["10.40.1.0/24", "10.40.2.0/24"]
}

variable "private_subnet_cidrs" {
  type    = list(string)
  default = ["10.40.11.0/24", "10.40.12.0/24"]
}

variable "api_image_tag" {
  description = "Tag already pushed to the PlantPulse API ECR repository."
  type        = string
  default     = "initial"
}

variable "frontend_image_tag" {
  description = "Tag already pushed to the PlantPulse frontend ECR repository."
  type        = string
  default     = "initial"
}

variable "api_cpu" {
  type    = number
  default = 512
}

variable "api_memory" {
  type    = number
  default = 1024
}

variable "frontend_cpu" {
  type    = number
  default = 256
}

variable "frontend_memory" {
  type    = number
  default = 512
}

variable "api_desired_count" {
  description = "Set to zero until a valid API image has been pushed to ECR."
  type        = number
  default     = 0
}

variable "frontend_desired_count" {
  description = "Set to zero until a valid frontend image has been pushed to ECR."
  type        = number
  default     = 0
}

variable "db_instance_class" {
  description = "Small development default; this is not a production sizing recommendation."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_allocated_storage" {
  type    = number
  default = 20
}

variable "db_backup_retention_days" {
  type    = number
  default = 1
}

variable "allowed_http_cidr" {
  description = "Public IPv4 CIDR allowed to reach the HTTP load balancer. Restrict this for real deployments."
  type        = string
  default     = "0.0.0.0/0"
}

variable "certificate_arn" {
  description = "Optional ACM certificate ARN. When supplied, HTTPS is enabled and HTTP redirects to HTTPS."
  type        = string
  default     = ""
}
