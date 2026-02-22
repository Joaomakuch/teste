provider "aws" {
  region = "us-east-1"
}

# Backend removed to use local state storage

data "aws_availability_zones" "available" {}

resource "aws_vpc" "main" {
  cidr_block = "10.0.0.0/16"
}

resource "aws_subnet" "public" {
  count                   = 2
  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(aws_vpc.main.cidr_block, 8, count.index)
  availability_zone       = data.aws_availability_zones.available.names[count.index]
  map_public_ip_on_launch = true
}

resource "aws_internet_gateway" "gw" {
  vpc_id = aws_vpc.main.id
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.gw.id
  }
}

resource "aws_route_table_association" "a" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_security_group" "alb_sg" {
  name        = "alb-sg"
  vpc_id      = aws_vpc.main.id
  ingress {
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_lb" "app" {
  name               = "tcc-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb_sg.id]
  subnets            = aws_subnet.public[*].id
  idle_timeout       = 4000
}

resource "aws_lb_target_group" "app" {
  name        = "tcc-targets"
  port        = 80
  protocol    = "HTTP"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"

  # REDUCE DRAIN TIME FOR FORCEFUL SHUTDOWN
  # This prevents the 5-minute hang during 'terraform destroy'
  deregistration_delay = 5

  health_check {
    path                = "/health"
    interval            = 60
    timeout             = 55
    healthy_threshold   = 2
    unhealthy_threshold = 10
    matcher             = "200"
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}

resource "aws_ecs_cluster" "main" {
  name = "tcc-cluster"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

# --- IAM & SECRETS (Also Boilerplate) ---

resource "aws_iam_role" "ecs_task_execution" {
  name = "ecsTaskExecutionRole"
  assume_role_policy = jsonencode({
    Version = "2012-10-17",
    Statement = [{ Action = "sts:AssumeRole", Effect = "Allow", Principal = { Service = "ecs-tasks.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy_attachment" "ecs_task_execution_policy" {
  role       = aws_iam_role.ecs_task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_secretsmanager_secret" "github_creds" {
  name = "github-container-token-tcc-v11"
  recovery_window_in_days = 0 # Force immediate deletion when destroyed
}

# --- OUTPUTS FOR THE APP SCRIPT ---

output "vpc_id" { value = aws_vpc.main.id }
output "public_subnets" { value = aws_subnet.public[*].id }
output "alb_sg_id" { value = aws_security_group.alb_sg.id }
output "target_group_arn" { value = aws_lb_target_group.app.arn }
output "ecs_cluster_id" { value = aws_ecs_cluster.main.id }
output "ecs_cluster_name" { value = aws_ecs_cluster.main.name }
output "execution_role_arn" { value = aws_iam_role.ecs_task_execution.arn }
output "execution_role_name" { value = aws_iam_role.ecs_task_execution.name }
output "http_listener_arn" { value = aws_lb_listener.http.arn }
output "github_secret_arn" { value = aws_secretsmanager_secret.github_creds.arn }
output "github_secret_id" { value = aws_secretsmanager_secret.github_creds.id }
output "alb_dns_name" { value = aws_lb.app.dns_name }