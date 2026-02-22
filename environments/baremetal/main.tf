provider "aws" {
  region = var.aws_region
}

data "aws_availability_zones" "available" {}

resource "aws_vpc" "main" {
  cidr_block = "10.0.0.0/16"
}

resource "aws_subnet" "public" {
  count                   = 2
  vpc_id                  = aws_vpc.main.id
  cidr_block = cidrsubnet(aws_vpc.main.cidr_block, 8, count.index)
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

resource "aws_security_group" "ec2_sg" {
  name        = "ec2-docker-sg"
  description = "Allow SSH and HTTP"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "SSH"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTP"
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

resource "aws_key_pair" "default" {
  key_name   = "tcc-key"
  public_key = file("~/.ssh/id_rsa.pub")
}

data "aws_ami" "amazon_linux2" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["amzn2-ami-hvm-*-arm64-gp2"]
  }
}

resource "aws_instance" "docker_host" {
  ami           = data.aws_ami.amazon_linux2.id
#   instance_type = "t3.micro"
#   instance_type = "t3.large"
  instance_type = "c7g.xlarge"
  subnet_id     = aws_subnet.public[0].id
  key_name      = aws_key_pair.default.key_name
  security_groups = [aws_security_group.ec2_sg.id]
  associate_public_ip_address = true

  user_data = <<-EOT
    #!/bin/bash
    set -e

    yum update -y
    amazon-linux-extras install docker -y

    # ----------------------------
    # SYSTEM LIMITS
    # ----------------------------

    cat <<EOF >> /etc/security/limits.conf
    * soft nofile 1000000
    * hard nofile 1000000
    root soft nofile 1000000
    root hard nofile 1000000
    EOF

    cat <<EOF >> /etc/systemd/system.conf
    DefaultLimitNOFILE=1000000
    EOF

    cat <<EOF >> /etc/systemd/user.conf
    DefaultLimitNOFILE=1000000
    EOF

    # ----------------------------
    # KERNEL NETWORK TUNING
    # ----------------------------

    cat <<EOF >> /etc/sysctl.conf

    # Increase max open files
    fs.file-max = 2000000

    # TCP backlog tuning
    net.core.somaxconn = 65535
    net.core.netdev_max_backlog = 65535

    # SYN backlog
    net.ipv4.tcp_max_syn_backlog = 65535

    # Ephemeral ports
    net.ipv4.ip_local_port_range = 1024 65535

    # Reuse TIME_WAIT sockets
    net.ipv4.tcp_tw_reuse = 1

    # Reduce FIN timeout
    net.ipv4.tcp_fin_timeout = 15

    EOF

    if modprobe nf_conntrack 2>/dev/null; then
      echo "nf_conntrack loaded"
      cat <<EOF >> /etc/sysctl.conf
    net.netfilter.nf_conntrack_max = 262144
    EOF
    else
      echo "nf_conntrack module not available"
    fi

    sysctl -p

    # ----------------------------
    # DOCKER SETUP
    # ----------------------------

    mkdir -p /usr/local/lib/docker/cli-plugins
    curl -SL https://github.com/docker/compose/releases/download/v2.25.0/docker-compose-linux-aarch64 \
      -o /usr/local/lib/docker/cli-plugins/docker-compose
    chmod +x /usr/local/lib/docker/cli-plugins/docker-compose

    systemctl daemon-reexec
    systemctl start docker
    systemctl enable docker

    echo "${var.ghcr_token}" | docker login ghcr.io -u ${var.ghcr_username} --password-stdin

    mkdir -p /opt/app
    cd /opt/app

    # Create docker-compose.yml
    cat <<EOF > docker-compose.yml
    version: "3.9"

    services:
      app:
        image: ${var.ghcr_image}
        ports:
          - "80:3000"
        environment:
          FOR_REAL: "true"
          STATS_URL: "${var.stats_base_url}/stats"
          REQUEST_LOG_URL: "${var.stats_base_url}/requests"
          STATS_ORIGIN: "baremetal"
          STATS_PERIOD: "250"
          PORT: "80"
        mem_limit: 2048m
        cpus: "1.0"
        ulimits:
          nofile:
            soft: 1000000
            hard: 1000000
        restart: unless-stopped
        network_mode: host
    EOF

    docker compose up -d
  EOT

  tags = {
    Name = "ec2-docker-instance"
  }
}
