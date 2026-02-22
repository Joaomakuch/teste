# Piloto

Teste feito para encontrar um "sweet spot" para a execução em série dos testes, ao final encontramos que essa
configuração parece ser a ideal para analisar o comportamento sem prejudicar as máquinas.

## Descrição

- Host: 1
- Cenário: CPU
- RPS: 1.000
- Intensidade: 50.000
- Duração: 60 segundos
- Execuções: 1 por ambiente
- CPU: 1 vCPU
- RAM: 2.048 MB

## Arquivos

- [20260216-183133-baremetal (84a99f11-b303-4959-a077-73f272e05429)](https://tcc-results.s3.us-east-1.amazonaws.com/20260216-183133-baremetal.tar.gz)
- [20260216-185026-cloud (83b56921-765d-4a24-8e0d-e14065196e15)](https://tcc-results.s3.us-east-1.amazonaws.com/20260216-185026-cloud.tar.gz)

## Análise

### CPU

Nada muito relevante, o baremetal esteve próximo de 25% de utilização de maneira mais estável, enquanto o cloud teve mais oscilações,
mas mantendo-se pouco acima disso.

### Memória

Cloud também teve um pouco mais de uso, mas em ambos os ambientes não passou-se mais de 10% de uso.

### Requisições simultâneas

Aqui podemos visualizar claramente que o baremetal segurou mais requisições simultâneas do que o cloud, mas isso pode ser um indicativo
negativo, precisamos analisar qual foi a vazão dessas requisições.

|                                           Baremetal                                           |                                         Cloud                                         |
|:---------------------------------------------------------------------------------------------:|:-------------------------------------------------------------------------------------:|
| ![piloto_baremetal_current_requests.png](piloto-static/piloto_baremetal_current_requests.png) | ![piloto_cloud_current_requests.png](piloto-static/piloto_cloud_current_requests.png) |

### Percentis da latência da requisição

O baremetal manteve uma crescente muito mais suave do que o cloud, segurando também a cauda dos percentis próximo do p50.

|                                               Baremetal                                               |                                             Cloud                                             |
|:-----------------------------------------------------------------------------------------------------:|:---------------------------------------------------------------------------------------------:|
| ![piloto_baremetal_requests_percentiles.png](piloto-static/piloto_baremetal_requests_percentiles.png) | ![piloto_cloud_requests_percentiles.png](piloto-static/piloto_cloud_requests_percentiles.png) |

### Vazão das requisições

O baremetal se manteve muito mais estável, enquanto o cloud teve alguns picos ao final da execução.

|                                       Baremetal                                       |                                     Cloud                                     |
|:-------------------------------------------------------------------------------------:|:-----------------------------------------------------------------------------:|
| ![piloto_baremetal_requests_rps.png](piloto-static/piloto_baremetal_requests_rps.png) | ![piloto_cloud_requests_rps.png](piloto-static/piloto_cloud_requests_rps.png) |

### Percentis de processamento

Aqui vemos claramente que o baremetal demorou um pouco mais de tempo para processar os percentis da cauda (p95 e p90), mas
ainda assim mantendo uma consistência ao longo da execução, enquanto o cloud manteve uma ótima execução para abaixo do p95, mas
teve execuções de p99 que ultrapassaram o maior p99 do baremetal, mostrando ser pouco confiável nas execuções mais "outliers".

|                                                 Baremetal                                                 |                                               Cloud                                               |
|:---------------------------------------------------------------------------------------------------------:|:-------------------------------------------------------------------------------------------------:|
| ![piloto_baremetal_processing_percentiles.png](piloto-static/piloto_baremetal_processing_percentiles.png) | ![piloto_cloud_processing_percentiles.png](piloto-static/piloto_cloud_processing_percentiles.png) |

### Vazão de processamento

Em ambos os casos a vazão se manteve estável entre 800 processamentos por segundo indicando um limite do quanto 1vCPU realmente suporta.

## Conclusão

Foi um bom piloto, acredito que com isso temos uma boa base para seguir nos testes e executar múltiplas runs nos ambientes para
analisar com mais detalhe a média das execuções.

# Teste com mais CPU disponível

Visto que nos resultados anteriores no piloto encontrei um limite de 800 rps nas vazões, tentamos entender se isso se dava
pela limitação da CPU, por isso realizamos um teste único com o baremetal, mas liberando até 4 CPUs para o container.

O teste se utilizou das mesmas configurações do piloto (1.000 RPS e intensidade 50.000)

[20260217-094842-baremetal (bade92da-0443-4155-abb5-8e282645406b)](https://tcc-results.s3.us-east-1.amazonaws.com/20260217-094842-baremetal.tar.gz)

## Conclusão

O uso de CPU aumentou relativamente mais do que no piloto.

E como esperado, a vazão em ambos os casos (requisição e processamento) chegou ao esperado de 1.000 RPS, confirmando que
o limite de 800 RPS encontrado no piloto se dá por conta do limite de CPU disponível.

|                    Vazão das requisições                    |                     Vazão de processamento                      |
|:-----------------------------------------------------------:|:---------------------------------------------------------------:|
| ![cpu_requests_rps.png](piloto-static/cpu_requests_rps.png) | ![cpu_processing_rps.png](piloto-static/cpu_processing_rps.png) |
