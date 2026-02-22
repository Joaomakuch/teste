# TCC

## Visão geral

A ideia é subir um serviço que consuma recursos da máquina, como CPU e memória, e comparar como esse consumo se comporta
em um ambiente gerenciado por uma nuvem e em uma máquina "bare metal" rodando Docker.

### Servidor HTTP

A aplicação se encontra no arquivo [main.go](main.go), e consiste em um servidor HTTP que calcula números primos. As duas rotas
principais do serviço são:

```shell
# Rota para realizar o cálculo
GET /primes?intensity=10000&limit_is_total=false&by_amount=false&correlation_id=123

# Rota para retornar as estatísticas de uso da máquina
GET /stats
```

### Ambientes

O setup dos dois ambientes foi descrito em arquivos Terraform localizados no [diretório environments](environments) contendo
um [SETUP.md](environments/SETUP.md) com os comandos principais para executar os ambientes, que brevemente consistem em:

```shell
# Comandos para iniciar o ambiente
terraform init
terraform validate
terraform apply -auto-approve -var-file="terraform.tfvars"

# Comando para desfazer o ambiente
terraform destroy -auto-approve
```

Após a execução do `terraform apply` uma URL será disponibilizada direcionando para o servidor.

### Cenários

Os cenários de teste estão configurados pelo k6 e estão no [script scenarios.js](k6/scenarios.js), podendo ser executados
com o comando:

```shell
k6 run --out csv=results.csv scenarios.js --env CORRELATION_ID=$(uuidgen) --env SCENARIO=scenario_4
```

### Coleta das estatísticas

Para coletar os dados existe um [script main.go](stats2/main.go) que realiza o polling na rota `/stats` e escreve em um arquivo
csv todo o output.

Para rodar o script é necessário informar a URL do servidor para a coleta dos dados:

```shell
go run main.go http://localhost:3000/stats
```


![Diagrama](diagrama.png)