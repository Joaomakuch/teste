# Teste de CPU em 5 iterações

O piloto confirmou um ambiente ideal para os testes, dessa forma seguimos testando com mais máquinas para encontrar uma média razoável
para a apresentação dos resultados. Além disso, aumentamos o tempo da execução para 150 segundos a fim de termos mais visão do comportamento ao longo do tempo.

## Descrição

- Host: 1
- Cenário: CPU
- RPS: 1.000
- Intensidade: 50.000
- Duração: 150 segundos
- Execuções: 5 por ambiente
- CPU: 1 vCPU
- RAM: 2.048 MB

## Arquivos

- [20260217-145400-baremetal](https://tcc-results.s3.us-east-1.amazonaws.com/20260217-145400-baremetal.tar.gz)
- [20260217-142734-cloud](https://tcc-results.s3.us-east-1.amazonaws.com/20260217-142734-cloud.tar.gz)

## Análise

### CPU

O uso de CPU na cloud apresentou uma maior porcentagem, mas também com uma variação difícil de analisar, talvez seja melhor
outro tipo de gráfico para esse caso.

|                        Baremetal                        |                      Cloud                      |
|:-------------------------------------------------------:|:-----------------------------------------------:|
| ![baremetal_cpu.png](testes-2-static/baremetal_cpu.png) | ![cloud_cpu.png](testes-2-static/cloud_cpu.png) |

> [!NOTE]
> TODO: analisar o motivo dessas variações

### Memória

O uso de memória em ambos permaneceu como esperado, abaixo de 10% de uso.

### Requisições simultâneas

A quantidade de requisições simultâneas do baremetal novamente teve picos maiores do que o da cloud.

|                                     Baremetal                                     |                                   Cloud                                   |
|:---------------------------------------------------------------------------------:|:-------------------------------------------------------------------------:|
| ![baremetal_current_requests.png](testes-2-static/baremetal_current_requests.png) | ![cloud_current_requests.png](testes-2-static/cloud_current_requests.png) |

> [!NOTE]
> TODO: analisar o motivo para explicar isso
> vou arriscar que o baremetal teve algum trabalho extra que acabou segurando mais requisições simultâneas, mas ainda assim
> conseguiu processar em um tempo razoável, como visto pelos últimos dois gráficos de tempo e rps de processamento

### Percentis da latência da requisição

O percentil da latência das requisições no baremetal apresentou uma maior consistência nos percentis p95 e p99 do que a cloud,
que teve uma maior variação e também p99 mais altos do que no baremetal.

|                                         Baremetal                                         |                                       Cloud                                       |
|:-----------------------------------------------------------------------------------------:|:---------------------------------------------------------------------------------:|
| ![baremetal_requests_percentiles.png](testes-2-static/baremetal_requests_percentiles.png) | ![cloud_requests_percentiles.png](testes-2-static/cloud_requests_percentiles.png) |

### Vazão das requisições

O baremetal apresentou uma variação maior na vazão das requisições.

|                                 Baremetal                                 |                               Cloud                               |
|:-------------------------------------------------------------------------:|:-----------------------------------------------------------------:|
| ![baremetal_requests_rps.png](testes-2-static/baremetal_requests_rps.png) | ![cloud_requests_rps.png](testes-2-static/cloud_requests_rps.png) |

### Percentis de processamento

Tivemos o mesmo resultado do teste piloto, o baremetal teve maiores latências em p95 e p99, mas obteve uma maior consistência
ao longo do tempo, enquanto o p99 da cloud apresentou uma consistência no p95, mas obteve as maiores latências em seu p99.

|                                           Baremetal                                           |                                         Cloud                                         |
|:---------------------------------------------------------------------------------------------:|:-------------------------------------------------------------------------------------:|
| ![baremetal_processing_percentiles.png](testes-2-static/baremetal_processing_percentiles.png) | ![cloud_processing_percentiles.png](testes-2-static/cloud_processing_percentiles.png) |

### Vazão de processamento

A vazão do baremetal teve uma grande queda por volta dos 60 segundos de execução, mas durante o início da execução obteve
uma ligeira vantagem quanto a cloud em manter uma execução constante de 800 rps. Assim como ao final do teste houve
uma maior constância do lado do baremetal, variando menos do que a cloud na quantidade de processamentos simultâneos.

|                                   Baremetal                                   |                                 Cloud                                 |
|:-----------------------------------------------------------------------------:|:---------------------------------------------------------------------:|
| ![baremetal_processing_rps.png](testes-2-static/baremetal_processing_rps.png) | ![cloud_processing_rps.png](testes-2-static/cloud_processing_rps.png) |

## Conclusão

> TBD