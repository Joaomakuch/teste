#!/bin/bash
set -e

echo "=============================="
echo " Updating system + installing dependencies"
echo "=============================="
sudo apt update -y
sudo apt install -y curl wget unzip tar gnupg software-properties-common ca-certificates \
  build-essential make gcc \
  zlib1g-dev libbz2-dev libreadline-dev libsqlite3-dev \
  libssl-dev libffi-dev liblzma-dev tk-dev xz-utils

echo "=============================="
echo " Installing k6 v1.0.0"
echo "=============================="
wget -q https://github.com/grafana/k6/releases/download/v1.0.0/k6-v1.0.0-linux-amd64.tar.gz
tar -xzf k6-v1.0.0-linux-amd64.tar.gz
sudo mv k6-v1.0.0-linux-amd64/k6 /usr/local/bin/k6
rm -rf k6-v1.0.0-linux-amd64 k6-v1.0.0-linux-amd64.tar.gz

echo "=============================="
echo " Installing Terraform v1.12.2"
echo "=============================="
wget -q https://releases.hashicorp.com/terraform/1.12.2/terraform_1.12.2_linux_amd64.zip
unzip -o terraform_1.12.2_linux_amd64.zip
sudo mv terraform /usr/local/bin/terraform
rm -f terraform_1.12.2_linux_amd64.zip

echo "=============================="
echo " Installing pyenv + Python 3.10.12"
echo "=============================="
if [ ! -d "$HOME/.pyenv" ]; then
  curl -s https://pyenv.run | bash
fi

# Configure pyenv for bash
if ! grep -q 'PYENV_ROOT' "$HOME/.bashrc"; then
  echo 'export PYENV_ROOT="$HOME/.pyenv"' >> ~/.bashrc
  echo 'export PATH="$PYENV_ROOT/bin:$PATH"' >> ~/.bashrc
  echo 'eval "$(pyenv init -)"' >> ~/.bashrc
  echo 'eval "$(pyenv virtualenv-init -)"' >> ~/.bashrc
fi

export PYENV_ROOT="$HOME/.pyenv"
export PATH="$PYENV_ROOT/bin:$PATH"
eval "$(pyenv init -)"
eval "$(pyenv virtualenv-init -)"

pyenv install -s 3.10.12
pyenv global 3.10.12

sudo apt install -y python3.10-venv

echo "=============================="
echo " Installing Go go1.24.1"
echo "=============================="
wget -q https://go.dev/dl/go1.24.1.linux-amd64.tar.gz
sudo rm -rf /usr/local/go
sudo tar -C /usr/local -xzf go1.24.1.linux-amd64.tar.gz
rm -f go1.24.1.linux-amd64.tar.gz

# Add Go to PATH
if ! grep -q '/usr/local/go/bin' "$HOME/.bashrc"; then
  echo 'export PATH=$PATH:/usr/local/go/bin' >> ~/.bashrc
fi

export PATH=$PATH:/usr/local/go/bin

echo "=============================="
echo " Installing AWS CLI v2"
echo "=============================="
curl -s "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "awscliv2.zip"
unzip -q awscliv2.zip
sudo ./aws/install
rm -rf aws awscliv2.zip

echo "=============================="
echo " Verifying Instance Profile IAM role"
echo "=============================="
ROLE_NAME=$(curl -s http://169.254.169.254/latest/meta-data/iam/security-credentials/ || true)

if [ -z "$ROLE_NAME" ]; then
  echo "⚠️ No IAM role attached (instance profile not detected)."
else
  echo "✅ IAM Role detected: $ROLE_NAME"
  echo "Checking AWS identity via STS..."
  aws sts get-caller-identity || echo "⚠️ AWS CLI installed, but STS call failed (permissions/network)."
fi

echo "=============================="
echo " Applying Linux tuning for high connections / high RPS load testing"
echo "=============================="

# 1) Increase system limits (nofile / nproc)
sudo tee /etc/security/limits.d/99-loadtest.conf >/dev/null <<LIMITS
* soft nofile 1000000
* hard nofile 1000000
* soft nproc  1000000
* hard nproc  1000000
root soft nofile 1000000
root hard nofile 1000000
root soft nproc  1000000
root hard nproc  1000000
LIMITS

# 2) systemd also enforces limits (important on Ubuntu)
sudo mkdir -p /etc/systemd/system.conf.d
sudo tee /etc/systemd/system.conf.d/99-loadtest.conf >/dev/null <<SYSTEMD
[Manager]
DefaultLimitNOFILE=1000000
DefaultLimitNPROC=1000000
SYSTEMD

# 3) Kernel TCP tuning
sudo tee /etc/sysctl.d/99-loadtest.conf >/dev/null <<SYSCTL
# Increase max open files (kernel)
fs.file-max = 2097152

# Increase network backlog queues
net.core.somaxconn = 65535
net.core.netdev_max_backlog = 65535
net.ipv4.tcp_max_syn_backlog = 65535

# Allow wider ephemeral port range
net.ipv4.ip_local_port_range = 1024 65000

# Reduce TIME_WAIT/FIN timeout pressure
net.ipv4.tcp_fin_timeout = 15
net.ipv4.tcp_tw_reuse = 1

# Increase TCP memory buffers
net.core.rmem_max = 134217728
net.core.wmem_max = 134217728
net.ipv4.tcp_rmem = 4096 87380 134217728
net.ipv4.tcp_wmem = 4096 65536 134217728

# Enable more TCP connections
net.ipv4.tcp_max_tw_buckets = 2000000

# Conntrack for massive outbound connections (NAT-heavy)
net.netfilter.nf_conntrack_max = 1048576
SYSCTL

# Apply sysctl changes now
sudo sysctl --system

# Reload systemd manager config
sudo systemctl daemon-reexec

echo "=============================="
echo " Installation complete ✅"
echo "=============================="
echo ""
echo "Versions installed:"
k6 version || true
terraform version || true
python --version || true
go version || true

echo ""
echo "Reload your shell if needed:"
echo "  source ~/.bashrc"
echo "Verify tuning:"
echo "  ulimit -n"
echo "  sysctl net.ipv4.ip_local_port_range"
echo "  sysctl net.core.somaxconn"
echo "Apply the terraform environments and pass the github token"