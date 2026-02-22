import http from 'k6/http';
import { check } from 'k6';
import { tagWithCurrentStageIndex } from 'https://jslib.k6.io/k6-utils/1.3.0/index.js';

//======================================================================================================================

const correlationId = __ENV.CORRELATION_ID || 'test-' + Date.now();
const scenarioToRun = __ENV.SCENARIO
const url = `http://` + __ENV.RUN_URL

const INTENSITY = 100_000;

const endpoint = `/primes?intensity=${INTENSITY}&limit_is_total=false&by_amount=false&async=true&correlation_id=${correlationId}`;
// const url = "http://localhost:3000";
// const url = `http://tcc-alb-711054977.us-east-1.elb.amazonaws.com`;
// const url = `http://98.81.10.157`;

//======================================================================================================================

// Carga do Pico
const PEAK_VUS = 10_000;
// Carga do Vale
const TROUGH_VUS = 1_000;
// Carga base
const BASE_VUS = 100;

const allScenarios = {
    scenario_1: { // Teste de Carga (Processamento Intensivo)
        executor: 'constant-vus', // número constante de VUs ativos
        vus: 1_000, // número de VUs
        exec: 'runTest',
    },
    scenario_2: { // Teste de Vazão (Requisições Simples)
        executor: 'constant-arrival-rate', // taxa constante de chegada
        rate: 1_000, // requisições por segundo
        preAllocatedVUs: 10_000,
        maxVUs: 50_000,
        gracefulStop: '600s', // isso vai corrigir o tempo que ta diferente do banco e dos percentis
    },
    scenario_3: { // Teste de Rampa (Crescimento Gradual)
        executor: 'ramping-vus', // aumento gradual e linear da carga
        stages: [ // TODO confirmar esses estágios
            // { duration: '3m45s', target: 1000 },
            // { duration: '1m0s', target: 1200 },
            // { duration: '15s', target: 0 },
            { duration: '3m45s', target: 10_000 },
            { duration: '1m0s', target: 12_000 },
            { duration: '15s', target: 0 },
        ],
        startVUs: 0,
        gracefulStop: '60s',
    },
    scenario_4: { // Teste de Resistência (Carga Sustentada)
        executor: 'ramping-vus', // aumento gradual e linear da carga
        stages: [ // TODO também confirmar esses estágios
            { duration: '2m', target: 800 },
            { duration: '30m', target: 800 },
            { duration: '1m', target: 0 },
        ],
        startVUs: 0,
    },
    scenario_5: { // Teste de Estresse (Picos Repetidos)
        executor: 'ramping-vus', // Executor mais flexível para múltiplas transições de carga
        stages: [
            // CICLO 1
            { duration: '1m', target: PEAK_VUS },   // 1. Rampa para o PICO
            { duration: '1m', target: PEAK_VUS },   // 2. Sustentação do PICO
            { duration: '1m', target: TROUGH_VUS }, // 3. Rampa para o VALE - Teste de recuperação do sistema
            { duration: '1m', target: TROUGH_VUS }, // 4. Sustentação do VALE

            // CICLO 2
            { duration: '1m', target: PEAK_VUS },   // 5. Rampa para o PICO
            { duration: '1m', target: PEAK_VUS },   // 6. Sustentação do PICO
            { duration: '1m', target: TROUGH_VUS }, // 7. Rampa para o VALE
            { duration: '1m', target: TROUGH_VUS }, // 8. Sustentação do VALE

            // CICLO 3 (Final)
            { duration: '1m', target: PEAK_VUS },   // 9. Rampa para o PICO
            { duration: '1m', target: PEAK_VUS },   // 10. Sustentação do PICO
            { duration: '1m', target: 0 },          // 11. Rampa final para 0 VUs
        ],
        startVUs: 0,
    },
    scenario_6: { // Teste de Pico (Carga Súbita)
        executor: 'ramping-vus',
        stages: [
            // Estágio 1: Carga Base (Warm-up e Base de Referência)
            // Objetivo: Estabilizar o sistema na carga base antes do pico.
            { duration: '20s', target: BASE_VUS },

            // Estágio 2: Subida SÚBITA para o Pico
            // Objetivo: Simular a chegada de tráfego inesperado. A duração deve ser muito curta.
            { duration: '10s', target: PEAK_VUS },

            // Estágio 3: Sustentação do Pico
            // Objetivo: Manter o pico massivo por um curto período (ex: 1m).
            { duration: '1m', target: PEAK_VUS },

            // Estágio 4: Queda SÚBITA de volta para a Base
            // Objetivo: Avaliar a recuperação imediata do sistema.
            { duration: '10s', target: BASE_VUS },

            // Estágio 5: Recuperação na Carga Base
            // Objetivo: Manter a carga base para medir o desempenho de recuperação (latência, erros)
            { duration: '2m', target: BASE_VUS },

            // Estágio 6: Desligamento
            { duration: '40s', target: 0 },
        ],

        startVUs: 0, // Inicia em 0, e sobe para 200 no Estágio 1.
        exec: 'runTest',
    },
};

//======================================================================================================================

export let options = {
    scenarios: {
        [scenarioToRun]: {
            ...allScenarios[scenarioToRun],
            exec: 'runTest',
            // duration: '30s',
            // duration: '5m',
            // duration: '150s',
        },
    },
    //todo verificar do graceful stop aqui
    noConnectionReuse: false,
    discardResponseBodies: true,
};

//======================================================================================================================

export function runTest() {
    if (allScenarios[scenarioToRun].stages !== undefined) {
        tagWithCurrentStageIndex();
    }

    const res = http.get(url + endpoint, {
        timeout: '600s',
    });

    check(res, { 'status is 200': (r) => r.status === 200 });
}

//======================================================================================================================

//k6 run load_test.js -e SCENARIO=scenario_1 -e CORRELATION_ID=$(uuidgen) --out json=results_join_requisicoes-baremetal_cenario1-1.json