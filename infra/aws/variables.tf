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


variable "worker_cpu" {
  description = "Fargate CPU units for each background worker."
  type        = number
  default     = 256
}

variable "worker_memory" {
  description = "Fargate memory in MiB for each background worker."
  type        = number
  default     = 512
}

variable "worker_desired_counts" {
  description = "Desired task counts. Keep zero until the matching external dependencies and secrets are configured."
  type        = map(number)
  default = {
    telemetry-ingestor            = 0
    knowledge-ingestion-worker    = 0
    preventive-maintenance-worker = 0
    overdue-work-order-worker     = 0
    sla-worker                    = 0
    email-delivery-worker         = 0
  }

  validation {
    condition = alltrue([
      for count in values(var.worker_desired_counts) : count >= 0 && count <= 2
    ])
    error_message = "Worker desired counts must be between zero and two."
  }

  validation {
    condition     = lookup(var.worker_desired_counts, "telemetry-ingestor", 0) <= 1
    error_message = "Run only one telemetry ingestor until MQTT client IDs and shared subscriptions are configured for horizontal scaling."
  }

  validation {
    condition = lookup(var.worker_desired_counts, "telemetry-ingestor", 0) == 0 || (
      var.mqtt_host != "" &&
      var.mqtt_username_parameter_arn != "" &&
      var.mqtt_password_parameter_arn != "" &&
      var.mqtt_ca_pem_parameter_arn != ""
    )
    error_message = "Enabling the telemetry ingestor requires an MQTT hostname and SSM parameter ARNs for username, password and trusted CA PEM."
  }

  validation {
    condition     = lookup(var.worker_desired_counts, "knowledge-ingestion-worker", 0) == 0 || var.openai_api_key_parameter_arn != ""
    error_message = "Enabling knowledge ingestion requires openai_api_key_parameter_arn."
  }

  validation {
    condition = lookup(var.worker_desired_counts, "email-delivery-worker", 0) == 0 || !var.email_delivery_enabled || (
      var.smtp_host != "" &&
      var.smtp_from_email != "" &&
      var.smtp_username_parameter_arn != "" &&
      var.smtp_password_parameter_arn != ""
    )
    error_message = "Enabling email delivery requires SMTP host, sender, and SSM parameter ARNs for username and password."
  }
}

variable "mqtt_host" {
  description = "Approved TLS MQTT broker hostname. Use a private VPN-connected endpoint for factory deployments."
  type        = string
  default     = ""
}

variable "mqtt_port" {
  type    = number
  default = 8883
}

variable "mqtt_username_parameter_arn" {
  description = "ARN of an existing SSM SecureString containing the ingestion username."
  type        = string
  default     = ""
}

variable "mqtt_password_parameter_arn" {
  description = "ARN of an existing SSM SecureString containing the ingestion password."
  type        = string
  default     = ""
}

variable "mqtt_ca_pem_parameter_arn" {
  description = "ARN of an existing SSM SecureString containing the trusted MQTT CA certificate PEM."
  type        = string
  default     = ""
}

variable "openai_api_key_parameter_arn" {
  description = "Optional ARN of an existing SSM SecureString containing the OpenAI API key."
  type        = string
  default     = ""
}

variable "smtp_host" {
  type    = string
  default = ""
}

variable "smtp_port" {
  type    = number
  default = 587
}

variable "smtp_from_email" {
  type    = string
  default = ""
}

variable "smtp_username_parameter_arn" {
  description = "Optional ARN of an existing SSM SecureString containing SMTP username."
  type        = string
  default     = ""
}

variable "smtp_password_parameter_arn" {
  description = "Optional ARN of an existing SSM SecureString containing SMTP password."
  type        = string
  default     = ""
}

variable "email_delivery_enabled" {
  type    = bool
  default = false
}
