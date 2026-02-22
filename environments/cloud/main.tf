provider "aws" {
  region = var.aws_region
}

# Use local backend for application state
terraform {
  backend "local" {
    path = "terraform.tfstate"
  }
}

# Pull data from the Infrastructure state stored locally
data "terraform_remote_state" "infra" {
  backend = "local"

  config = {
    path = "${path.module}/boilerplate/terraform.tfstate"
  }
}

resource "aws_iam_policy" "ecs_secrets_access" {
  name = "ecs-secrets-access"

  policy = jsonencode({
    Version = "2012-10-17",
    Statement = [
      {
        Effect   = "Allow",
        Action = ["secretsmanager:GetSecretValue"],
        Resource = data.terraform_remote_state.infra.outputs.github_secret_arn
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "attach_secrets_policy" {
  role       = data.terraform_remote_state.infra.outputs.execution_role_name
  policy_arn = aws_iam_policy.ecs_secrets_access.arn
}

resource "aws_secretsmanager_secret_version" "github_creds_version" {
  secret_id = data.terraform_remote_state.infra.outputs.github_secret_id
  secret_string = jsonencode({
    username = var.ghcr_username,
    password = var.ghcr_token
  })

  lifecycle {
    ignore_changes = [
      secret_string
    ]
  }
}

resource "aws_cloudwatch_log_group" "tcc_logs" {
  name              = "/ecs/tcc-v4"
  retention_in_days = 1

  # Force destroy the log group even if it contains logs
  skip_destroy = false
}

resource "aws_ecs_task_definition" "tcc_task" {
  family                   = "tcc-task"
  cpu                      = "1024"
  memory                   = "2048"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  execution_role_arn       = data.terraform_remote_state.infra.outputs.execution_role_arn

  runtime_platform {
    cpu_architecture        = "ARM64"
    operating_system_family = "LINUX"
  }

  container_definitions = jsonencode([{
    name  = "tcc"
    image = var.ghcr_image
    portMappings = [{ containerPort = 80, hostPort = 80, protocol = "tcp" }]
    essential    = true,
    # Stop timeout ensures the container is killed faster if it doesn't respond to SIGTERM
    stopTimeout = 2
    repositoryCredentials = {
      credentialsParameter = aws_secretsmanager_secret_version.github_creds_version.arn
    }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.tcc_logs.name
        awslogs-region        = var.aws_region
        awslogs-stream-prefix = "tcc"
      }
    }
    environment = [
      { name = "PORT", value = "80" },
      { name = "STATS_URL", value = "${var.stats_base_url}/stats" },
      { name = "FOR_REAL", value = "true" },
      { name = "STATS_ORIGIN", value = "cloud" },
      { name = "STATS_PERIOD", value = "250" },
      { name = "REQUEST_LOG_URL", value = "${var.stats_base_url}/requests" }
    ]
  }])
}

resource "aws_ecs_service" "tcc_service" {
  name            = "tcc-service"
  cluster         = data.terraform_remote_state.infra.outputs.ecs_cluster_id
  task_definition = aws_ecs_task_definition.tcc_task.arn
  launch_type     = "FARGATE"
  desired_count   = var.desired_count

  # Allows Terraform to delete the service more aggressively
  force_new_deployment = true

  network_configuration {
    subnets          = data.terraform_remote_state.infra.outputs.public_subnets
    assign_public_ip = true
    security_groups  = [data.terraform_remote_state.infra.outputs.alb_sg_id]
  }

  load_balancer {
    target_group_arn = data.terraform_remote_state.infra.outputs.target_group_arn
    container_name   = "tcc"
    container_port   = 80
  }
}

resource "aws_iam_role" "autoscale" {
  name = "tcc-service-autoscale-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17",
    Statement = [{ Action = "sts:AssumeRole", Effect = "Allow", Principal = { Service = "application-autoscaling.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy_attachment" "autoscale_policy" {
  role       = aws_iam_role.autoscale.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonEC2ContainerServiceAutoscaleRole"
}

resource "aws_appautoscaling_target" "tcc_target" {
  service_namespace  = "ecs"
  resource_id        = "service/${data.terraform_remote_state.infra.outputs.ecs_cluster_name}/${aws_ecs_service.tcc_service.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  role_arn           = aws_iam_role.autoscale.arn
  min_capacity       = var.desired_count
  max_capacity       = var.desired_count
}

output "alb_url" {
  value       = data.terraform_remote_state.infra.outputs.alb_dns_name
  description = "Public DNS name of the Application Load Balancer (fetched from infra state)"
}

output "url" {
  value       = "http://${data.terraform_remote_state.infra.outputs.alb_dns_name}"
}
