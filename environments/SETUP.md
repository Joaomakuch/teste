# Como rodar

_Pré-requisitos:_
- Instalar o Terraform
- Instalar o AWS CLI e configurar a credencial
- Adicionar a credencial de leitura do GHCR no [terraform.tfvars](terraform.tfvars)
- Configurar a quantidade de instâncias no mesmo arquivo
- SSH id_rsa

## Comandos para rodar:

```shell
terraform init
terraform validate
terraform apply -auto-approve -var-file="terraform.tfvars"
```

## Comando para desfazer:

```shell
terraform destroy -auto-approve
```

## Outros comandos:

```shell
aws ecs list-task-definitions
aws ecs deregister-task-definition --task-definition <arn>
```

```shell
aws secretsmanager list-secrets
aws secretsmanager delete-secret --secret-id github-container-token --force-delete-without-recovery
```

```shell
ssh -i ~/.ssh/id_rsa ec2-user@54.88.156.94
```

```shell
cat /var/log/cloud-init-output.log
cat /var/log/cloud-init.log
tail -f /var/log/cloud-init-output.log
```

## IAM para a credencial:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "iam:*",
        "secretsmanager:*",
        "ecs:*",
        "elasticloadbalancing:*",
        "ec2:*",
        "logs:*",
        "cloudwatch:*",
        "s3:*",
        "application-autoscaling:*"
      ],
      "Resource": "*"
    }
  ]
}
```

Ou esse segundo o GPT (mas fiquei com preguiça de testar):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "iam:CreateRole",
        "iam:PassRole",
        "iam:AttachRolePolicy",
        "iam:GetRole",
        "iam:GetPolicy",
        "iam:ListPolicies",
        "iam:PutRolePolicy",
        "iam:DeleteRole",
        "iam:DeleteRolePolicy",
        "iam:DetachRolePolicy",
        "secretsmanager:CreateSecret",
        "secretsmanager:PutSecretValue",
        "secretsmanager:GetSecretValue",
        "secretsmanager:DescribeSecret",
        "secretsmanager:DeleteSecret",
        "ecs:*",
        "elasticloadbalancing:*",
        "ec2:*",
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
        "logs:DescribeLogGroups",
        "logs:DescribeLogStreams",
        "logs:ListTagsForResource",
        "cloudwatch:PutMetricData",
        "cloudwatch:GetMetricStatistics",
        "cloudwatch:ListMetrics",
        "s3:PutObject",
        "s3:GetBucketAcl",
        "s3:ListBucket"
      ],
      "Resource": "*"
    }
  ]
}
```

## Construir imagem (tem um role pra funcionar o arm):

```shell
docker buildx create --use --name tcc-builder
docker buildx inspect --bootstrap

docker buildx build \
  --platform linux/arm64,linux/amd64 \
  --push \
  -t ghcr.io/marcos-travasso/tcc-prime:15 \
  -t ghcr.io/marcos-travasso/tcc-prime:latest .
```