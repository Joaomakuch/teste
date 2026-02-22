### Instalar

```shell
sudo apt install k6
```

### Como rodar o teste

1. Inicie o ambiente desejado e aguarde a rota `/health` estar disponível
2. Altere a URL na variável `url` do [load_test.js](load_test.js)
3. Rode o comando com o cenário desejado e um nome diferente para o output JSON

```shell
k6 run load_test.js -e SCENARIO=scenario_2 -e CORRELATION_ID=$(uuidgen) --out json=results_requisicoes.json
```