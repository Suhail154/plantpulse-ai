# PlantPulse AI — AWS infrastructure blueprint

This directory contains Terraform for a future AWS deployment. **It does not create anything until someone explicitly runs `terraform apply` in an AWS account.** No AWS account, credentials, or paid resources are needed to review these files or run the repository's CI validation.

## Architecture

- VPC across two Availability Zones.
- Public Application Load Balancer and public application subnets.
- ECS Fargate services for the existing React frontend and FastAPI backend.
- Private RDS PostgreSQL 16 database with encrypted storage and pgvector-compatible PostgreSQL.
- ECR repositories for the two container images.
- Private S3 bucket for knowledge documents and future backup artifacts.
- SSM Parameter Store SecureString values for the database URL and JWT secret.
- CloudWatch log groups with 14-day retention.\n- Separate ECS Fargate services for MQTT telemetry ingestion, RAG knowledge ingestion, preventive maintenance, overdue work orders, SLA checks and email delivery.
- Security groups that keep PostgreSQL private and allow application ports only from the load balancer.

The AWS worker slice deploys the existing MQTT telemetry ingestor, RAG ingestion, preventive maintenance, overdue work-order, SLA and optional email workers as separate ECS services. It requires an approved TLS broker hostname and pre-created SSM SecureString parameters for its username, password and CA certificate PEM. Use a private VPN-connected broker endpoint for a factory deployment; a VPN is a separate prerequisite and is not created by this Terraform baseline. Do not expose factory networks directly to the public internet. OPC UA remains on the factory-side gateway, where it can read local control-system data without opening inbound cloud access. Do not expose PLCs or permit machine-control writes.

## Important cost warning

Terraform validation in GitHub Actions is free within the applicable GitHub Actions quota and does not contact AWS to create resources. **Applying this configuration is not free.** RDS, the Application Load Balancer, ECS Fargate, NAT/data transfer if added later, ECR storage, S3, logs and public IPv4 addresses can incur charges even for a small deployment.

The defaults are deliberately conservative:
- ECS desired counts are zero until images have been pushed and reviewed.
- No NAT Gateway is created (it has a recurring hourly charge). Fargate tasks use public subnets with public IPs, but their security group accepts application traffic only from the ALB.
- RDS is a small single-AZ development class with encrypted storage and a short backup retention.
- Database deletion protection and Terraform `prevent_destroy` are enabled.

These are cost-conscious starting defaults, not a free-tier guarantee or a production sizing recommendation. Before any future apply, review the current AWS pricing for the selected region, use the AWS Pricing Calculator, set an AWS Budget and billing alerts, and inspect the Terraform plan. A budget alert is not a hard spending cap.

## Validate without AWS credentials

From this directory:

```bash
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
```

These commands validate the configuration and download provider plugins; they do not create cloud resources. The CI workflow performs the same checks.

## Future deployment sequence

1. Create an AWS account and enable MFA on the root user; do not create root access keys.
2. Create a least-privilege deployment identity and configure AWS CLI credentials locally.
3. Set a billing budget and alert before provisioning.
4. Build and push the backend and frontend images to the ECR repositories. The backend image is reused by the API and each background worker with a different container command.\n5. Create SSM SecureString parameters for the MQTT broker username, password and trusted CA PEM; pass only their parameter ARNs in Terraform variables. If RAG ingestion is enabled, also provide the OpenAI API key parameter ARN. SMTP credentials are optional and should be supplied only if email delivery is enabled. Set worker counts above zero only after all dependencies are reachable and secrets are present.
6. Configure the production API environment variables, CORS origin, RAG settings, and object storage integration. The current application must be updated to use S3 for uploaded knowledge files before setting `KNOWLEDGE_STORAGE_BACKEND=s3`; this blueprint does not claim that integration already exists.
7. Provide a domain and ACM certificate, then set `certificate_arn` and restrict `allowed_http_cidr` as appropriate.
8. Run `terraform plan`, review every resource and estimated charge, and only then consider `terraform apply`.
9. Test database migrations, login, telemetry, background workers, WebSockets, backups and restore in a non-production environment before onboarding factory systems.

## Known gaps before production

This is an initial cloud foundation, not a complete cloud migration. It does not deploy the MQTT broker itself, an OPC UA cloud gateway, scheduled backups, WAF, VPN/private factory connectivity, autoscaling, high availability, disaster recovery, centralized alerting, or automated certificate/DNS management. Worker services default to zero tasks; enable them only after their dependencies and secrets are in place. The telemetry ingestor is intentionally limited to one task until MQTT shared-subscription/client-ID scaling is designed. The backend currently stores knowledge uploads locally; S3 bucket provisioning alone does not migrate that storage path. Add and test those integrations as separate milestones.

Never commit Terraform state, `.tfvars`, AWS credentials, generated passwords, private keys, or customer data. Terraform state can contain secrets; use a protected remote state backend with encryption, locking and restricted access before a team/production deployment.
