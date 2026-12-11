# AWS deployment spec

This is the design the `aws-infra` agent implements. Change this file first when the design changes.

## Target architecture (per environment)

```
Users -> Route 53 -> Application Load Balancer (HTTPS via ACM; HTTP redirects to HTTPS)
      -> ECS Fargate service "web" (gunicorn; image from ECR; 1 task in dev, 2 in prod)
      -> RDS PostgreSQL 16 (private subnets, encrypted, automated backups)

EventBridge Scheduler (daily, facility time zone) -> ECS RunTask: python manage.py run_rules
Each deploy: ECS RunTask python manage.py migrate, then update the web service
Secrets Manager: DJANGO_SECRET_KEY, database credentials -> injected as environment variables
S3: cage-card PDFs, gel images (later), nightly exports; public access blocked, encrypted, versioned
CloudWatch: logs for every task; alarms on 5xx rate, unhealthy targets, RDS CPU and storage, failed scheduled runs
Optional later: SES for email alerts; CloudFront + S3 for the frontend build
```

## Decisions

- Infrastructure as code: AWS CDK v2 in Python under `infra/`, with `dev` and `prod` stacks (separate AWS accounts if possible). Nothing is created by hand.
- CI/CD: GitHub Actions assumes an IAM role through OIDC (no stored access keys): test, build, push to ECR, migrate, deploy. Dev deploys on merge; prod needs a manual approval.
- Health check: `GET /healthz`, answered by `config/health.py` before host validation.
- Configuration comes from the environment variables read in `config/settings.py`: `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `POSTGRES_*`, `TIME_ZONE`, `COLONY_ADDONS`, `COLONY_WEBHOOK_URL`.
- Cost: no NAT gateway in dev (it bills by the hour even when idle). Use VPC endpoints, or run dev tasks in public subnets whose security group accepts traffic only from the load balancer. Smallest practical RDS instance in dev.
- Backups: RDS automated backups for at least 7 days, plus a nightly logical dump to S3, retained per your institution's data-retention rules.
- Deletion protection and a final snapshot on the production database.

## Before real colony data goes in

- Confirm with Scripps IT or research computing that the AWS account is approved for institutional research data, and how single sign-on should work (SAML or OIDC through the institution's identity provider).
- If any AI service (for example Claude through Amazon Bedrock) will process colony data, check Scripps Policy 708 on acceptable AI use first: https://scrippsresearch.sharepoint.com/sites/adminguide
