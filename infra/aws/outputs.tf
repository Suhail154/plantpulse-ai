output "load_balancer_url" {
  description = "HTTP URL for the application. Configure an ACM certificate and DNS before production use."
  value       = "http://${aws_lb.main.dns_name}"
}

output "api_ecr_repository" {
  value = aws_ecr_repository.api.repository_url
}

output "frontend_ecr_repository" {
  value = aws_ecr_repository.frontend.repository_url
}

output "knowledge_bucket" {
  value = aws_s3_bucket.knowledge.bucket
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "database_endpoint" {
  value = aws_db_instance.main.address
}
