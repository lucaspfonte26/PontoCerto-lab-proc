# PontoCerto — Monitoramento Remoto de Temperatura de Bebidas

**PCS3732 — Laboratório de Processadores** · Escola Politécnica da USP
**Grupo:** André Dias Terra · Daniel Fialho Caetano da Silva · Lucas Pereira Fontenele
**Entrega 1 — Estruturação do Projeto** · 28/07/2026

---

## 1. Motivação

Bebidas têm uma faixa estreita de temperatura ideal — uma pilsen serve-se entre
2 °C e 4 °C, e abaixo de 0 °C congela e rompe a lata. O usuário não consegue
acompanhar isso à distância sem abrir o recipiente. O caso mais custoso é a
bebida esquecida no congelador, em que nenhum aviso é dado até o estrago.

As soluções existentes **medem, mas não preveem**. Saber que a bebida está a
8,4 °C ajuda pouco; saber que ela chega ao ponto em quatro minutos permite
planejar. É essa a contribuição pretendida.

**Projetos similares:** termômetros Bluetooth comerciais
([Inkbird](https://inkbird.com/), ThermoPro) alarmam por limiar, sem previsão e
com poucos metros de alcance; o [ESPHome Dallas
Sensor](https://esphome.io/components/sensor/dallas_temp.html) publica leituras
de DS18B20 em ESP32, mas exige infraestrutura de automação residencial; o
[Raspberry Pi Temperature
Monitor](https://www.instructables.com/Raspberry-Pi-Temperature-Monitor/) tem
ponto de medição fixo, sem nó móvel. Nenhum estima o tempo restante até a faixa
ideal a partir de um único sensor.

**No contexto da disciplina**, o projeto é um sistema heterogêneo de dois
processadores cuja divisão de papéis decorre de restrição física: o **ESP32-C3**
(RISC-V RV32IMC, single-core, sem MMU) executa um laço periódico determinístico
preso à lata; o **Raspberry Pi 3** (ARM Cortex-A53 quad-core, Linux) concentra
tarefas concorrentes sob escalonamento não determinístico. O contraste entre os
dois modelos de execução é o objeto de estudo.

## 2. Objetivos

**Geral:** monitorar a temperatura de uma bebida à distância, prever o tempo até
a faixa de consumo ideal e alertar na transição, sem depender de infraestrutura
de rede externa.

**Específicos:**
1. Aquisição não bloqueante por DS18B20, com validação das falhas do sensor e filtragem.
2. Comunicação sem fio que preserve as leituras durante indisponibilidade de rede.
3. Classificação com histerese e previsão por ajuste da curva de resfriamento.
4. Persistência do histórico resistente a reinicialização.
5. Duas saídas: aplicação web no celular e painel físico local.
6. Validação por testes automatizados e experimentos de bancada.
7. Caracterização comparativa da temporização nos dois processadores.

## 3. Requisitos funcionais

| ID | Requisito | Critério de aceitação |
|---|---|---|
| RF01 | Medir a temperatura continuamente | 1 leitura/s, resolução de 12 bits (0,0625 °C) |
| RF02 | Descartar leituras inválidas | Recusar −127 °C, 85,0 °C e valores fora de −30..60 °C |
| RF03 | Filtrar ruído | Mediana móvel de 5 amostras; pico isolado não se propaga |
| RF04 | Transmitir à central | POST a 1 Hz com `seq` e `uptime_ms` por leitura |
| RF05 | Preservar leituras sem rede | Buffer de 30 min no nó; reenvio em lote ao reconectar |
| RF06 | Classificar quanto à faixa alvo | `SEM_DADOS`, `OFFLINE`, `QUENTE_DEMAIS`, `NO_PONTO`, `GELADA_DEMAIS`; `OFFLINE` decorre da ausência de **contato**, não da idade do dado |
| RF07 | Indicar tendência térmica | `ESFRIANDO`, `ESQUENTANDO` ou `ESTAVEL` |
| RF08 | Prever tempo até o alvo | Estimativa em segundos com nível de confiança |
| RF09 | Identificar alvo inalcançável | Informar a condição em vez de estimar |
| RF10 | Alertar na chegada ao ponto | Buzzer, LED, LCD e celular disparam uma vez, na transição |
| RF11 | Alertar risco de congelamento | Padrão sonoro distinto em `GELADA_DEMAIS` |
| RF12 | Configurar a faixa alvo | Perfis e valores personalizados, pelo celular |
| RF13 | Registrar e exibir histórico | Persistência e curva das últimas N minutos |
| RF14 | Informar saúde do enlace | RSSI, pacotes recebidos e perdidos, idade da última leitura e do último contato |
| RF15 | Exibir o endereço da central | IP no LCD durante a inicialização |

## 4. Requisitos não funcionais

| ID | Requisito | Critério de aceitação |
|---|---|---|
| RNF01 | Operar sem infraestrutura externa | Central como ponto de acesso; sem internet, DNS ou nuvem |
| RNF02 | Não bloquear o laço do nó | Amostragem prossegue durante reconexão de rede |
| RNF03 | Tolerar queda de rede | Nenhuma leitura perdida em interrupções de até 30 min |
| RNF04 | Tolerar falha de sensor | Sistema operante, falha sinalizada pelo LED |
| RNF05 | Alerta não repetitivo | Histerese de 0,3 °C na fronteira da faixa |
| RNF06 | Reconstruir a linha do tempo | Lote atrasado reposicionado por `uptime_ms` |
| RNF07 | Núcleo testável sem hardware | `nucleo/` não importa GPIO, rede ou banco |
| RNF08 | Autonomia do nó | Operação contínua por toda a sessão de uso |
| RNF09 | Interface autocontida | Nenhum recurso externo (CDN, fonte, biblioteca remota) |
| RNF10 | Código documentado | Docstrings no padrão Google |

## 5. Arquitetura

![Arquitetura de blocos](diagramas/arquitetura-blocos.svg)

*Fonte editável: [`diagramas/arquitetura-blocos.d2`](diagramas/arquitetura-blocos.d2)*

### 5.1 Arquitetura física

A fronteira entre os blocos vem de uma restrição física: **o nó acompanha a
bebida; a central acompanha o usuário.**

O **nó** fica preso à lata por braçadeira, com o DS18B20 isolado termicamente da
braçadeira e em contato com o corpo do recipiente. A medição é por contato
externo, não por imersão: a sonda nunca toca a bebida, o que dispensa cuidado de
higiene e permite monitorar recipiente fechado. O isolamento é o que torna a
leitura confiável — sem ele, mede-se uma média entre a lata e o ar. Alimentação
por powerbank USB.

A **central** (Raspberry Pi 3 + Freenove Projects Board) recebe a telemetria,
decide, persiste, serve a interface e cria a própria rede Wi-Fi. O **cliente** é
qualquer celular com navegador conectado a essa rede.

**Pinagem do ESP32-C3:** 1-Wire no GPIO 4 (com pull-up de 4,7 kΩ) e LED de status
no GPIO 8. Os GPIO 2, 8 e 9 são *strapping pins* — seu nível no boot determina o
modo de inicialização do chip (ESPRESSIF, 2023) — por isso o barramento foi
alocado no GPIO 4. **Pinagem do Raspberry**, já validada nos experimentos 7 e 8:
LCD1602 no I²C (GPIO 2/3), buzzer no GPIO 4, LED no GPIO 17.

### 5.2 Arquitetura de software

**Regra estrutural:** `nucleo/` não importa hardware, rede nem banco. Recebe
`Leitura`, devolve `EstadoLata` — função pura de dados para dados. Toda a lógica
de decisão fica testável sem um Raspberry ligado, o que viabiliza a suíte da
Seção 8.

```
src/esp32/pontocerto_node/   config.h · sensor_temp · net_link · status_led
src/raspberry/nucleo/        modelo · filtro · maquina_estados · estimador   (puro)
src/raspberry/infra/         receptor (parse, tempo, perda) · repositorio (SQLite)
src/raspberry/drivers/       display · buzzer · led        (reuso do experimento 8)
src/raspberry/hmi/ · web/    painel local · servidor + aplicação
tests/                       pytest, sem hardware
```

**Concorrência na central:** duas linhas de execução sobre estado protegido por
exclusão mútua — o servidor web (atende o POST do nó e os GET da aplicação) e o
trabalhador de apresentação (consome transições de uma fila e conduz LCD, buzzer
e LED sem bloquear o servidor).

**Estados e alerta:** a posição em relação à faixa alvo é o estado; a tendência
térmica é atributo derivado da inclinação, e não provoca transição — separá-las
evita duplicar cada estado por combinação. A histerese de 0,3 °C impede que uma
bebida estacionada na fronteira alterne a cada leitura e faça o alarme tocar
repetidamente. Alertas disparam na borda da transição, uma única vez.

### 5.3 Decisões de projeto

**O nó permanece sempre acordado.** Powerbanks cortam a saída abaixo de ~50–100 mA,
interpretando corrente baixa como fim de carga; um nó em *deep sleep* seria
desligado pela própria fonte. A operação contínua é requisito da fonte, não
simplificação.

**A central é o ponto de acesso.** Sendo o ponto de acesso, ela é o gateway por
construção — o firmware obtém o endereço via DHCP (`WiFi.gatewayIP()`), sem IP
fixo no código e sem mDNS. O sistema fica imune à política de rede institucional,
que normalmente isola dispositivos entre si.

**A temperatura ambiente é inferida, não medida.** Pela lei do resfriamento de
Newton, $dT/dt = -(T - T_{amb})/\tau$ — que é **linear no plano $(T,\ dT/dt)$**.
Uma regressão linear simples sobre os pares (temperatura, derivada) fornece
$\tau = -1/a$ e $T_{amb} = -c/a$ de uma vez, sem solver não linear e sem segundo
sensor. O tempo restante decorre em forma fechada:

$$t_{ETA} = \tau \cdot \ln\!\left(\frac{T_{atual} - T_{amb}}{T_{alvo} - T_{amb}}\right)$$

Quando o alvo está além do ambiente inferido, o argumento é negativo e não há
solução — porque a bebida realmente nunca chegará lá. O sistema informa a
condição (RF09) em vez de apresentar um número arbitrário.

**O alvo é faixa, não ponto.** A medição por contato tem desvio e atraso; anunciar
valor pontual seria precisão falsa. A caracterização desse desvio está planejada
para a Semana 3 (E02).

**Transporte HTTP em vez de MQTT.** Elimina o broker e transforma a detecção de nó
ausente em lógica própria por timeout — que, sendo código puro, é coberta por
teste automatizado, ao contrário do mecanismo equivalente do MQTT.

**Escopo de uma bebida.** Uma lata, um sensor. As costuras de generalização foram
mantidas por custarem quase nada (`id` no payload, estado indexado, coluna no
banco, `/api/estado` devolvendo lista). Múltiplos nós constam como trabalho futuro.

## 6. Ferramentas

**Linguagens:** C++ (Arduino) no firmware — toolchain oficial do ESP32 e convenção
dos experimentos 1 a 5; Python 3 na central — sugerida pelo enunciado e convenção
do experimento 8; HTML/CSS/JS na interface — sem etapa de build e sem dependência
externa (RNF09).

**Bibliotecas:** `OneWire` e `DallasTemperature` (1-Wire e DS18B20); `WiFi` e
`HTTPClient` (nativas do core ESP32); `Flask` (servidor); `gpiozero` (GPIO);
`sqlite3` (persistência, biblioteca padrão); `LCD1602` da Freenove, reusada do
experimento 8; `pytest` (testes); `D2` (diagramas com fonte versionada).

**Hardware:** ESP32-C3 SuperMini (RISC-V RV32IMC, 160 MHz, 400 KB SRAM, Wi-Fi
2,4 GHz); Raspberry Pi 3 (ARM Cortex-A53 quad-core 64 bits, 1 GB); Freenove
Projects Board; DS18B20 estanque de aço inox (1-Wire, 12 bits); resistor de
4,7 kΩ, LCD1602 I²C, buzzer passivo, LED; powerbank USB 5 V; braçadeira com
isolamento térmico.

## 7. Metodologia

### 7.1 Contratos de interface

Três contratos foram congelados nesta entrega, e é o que permite os três
integrantes trabalharem em paralelo sem dependência mútua.

**C1 — nó → central.** `POST /api/telemetria`:

```json
{"id": "lata01", "rssi": -58, "uptime_ms": 1860000,
 "leituras": [{"seq": 1234, "t": 7.42, "uptime_ms": 998877}]}
```

`leituras` é **sempre** array: operação normal é lote de 1, recuperação de queda é
lote de N — um caminho de código, sem caso especial. `seq` mede perda de pacotes;
o `uptime_ms` de cada leitura reconstrói a linha do tempo de amostras atrasadas.
Sem ele, um lote de recuperação seria carimbado inteiro com o instante de chegada
e a curva ficaria inutilizável.

O `uptime_ms` do topo é o relógio do nó no instante do **envio**, e não o de
nenhuma leitura. Ele foi acrescentado na semana 2, ao se verificar que o nó drena
o buffer do mais antigo para o mais novo, 60 leituras por POST: no primeiro POST
de uma recuperação, a amostra mais recente do lote pode ter meia hora de idade.
Com apenas os carimbos das leituras, a central só poderia supor que ela acabou de
ser medida — e empurraria meia hora de curva para o presente, anulando a razão de
existir do buffer. Com o campo, a central estima **uma vez** a diferença entre os
dois relógios e posiciona cada amostra onde ela de fato ocorreu.

**C2 — núcleo → apresentação.** O objeto `EstadoLata`: temperatura, posição,
tendência, faixa alvo, estimativa e saúde do enlace.

**C3 — central → interface.** `POST /api/telemetria` (ingestão) ·
`GET /api/estado` (lista de `EstadoLata`) · `GET /api/historico/<id>` (série para
a curva) · `POST /api/alvo` (define a faixa).

### 7.2 Organização do trabalho

Três frentes: **firmware** (aquisição, filtragem, enlace, buffer); **núcleo e
persistência** (estados, estimador, banco, testes); **interface e painel**
(servidor, aplicação, LCD/buzzer/LED).

Repositório público, desenvolvimento em *branches* integradas por *pull request*,
commits incrementais e uma Release por semana; entrega final consolidada em `main`.
Cada componente é implementado e validado isoladamente antes da integração,
seguindo o método dos experimentos 7 e 8.

## 8. Testes planejados

**Automatizados** (`pytest`, sem hardware — viabilizados pela regra da Seção 5.2):

| # | Teste | Requisito |
|---|---|---|
| T01 | Rejeição dos sentinelas −127 °C e 85,0 °C | RF02 |
| T02 | Rejeição de valores fora da faixa plausível | RF02 |
| T03 | Mediana móvel: pico isolado não se propaga | RF03 |
| T04 | Reconstrução da linha do tempo em lote atrasado | RNF06 |
| T05 | Contagem de perda pelo `seq`, incluindo reinício do nó | RF14 |
| T06 | Histerese: oscilação na fronteira não troca de estado | RNF05 |
| T07 | Alerta dispara uma única vez por transição | RF10, RF11 |
| T08 | Detecção de `OFFLINE` por timeout | RF06 |
| T09 | Estimador recupera τ e T_amb de curva sintética com ruído | RF07, RF08 |
| T10 | Estimador identifica alvo inalcançável | RF09 |
| T11 | Repositório grava lote e consulta janela | RF13 |

T09 tem valor metodológico: gera-se uma curva a partir de valores **conhecidos**
de τ e T_amb, soma-se ruído, e verifica-se que o estimador recupera ambos dentro
de tolerância — a única forma de validar o estimador sem bancada.

**Experimentos de bancada** (Semana 3):

| # | Experimento | Grandeza medida | Requisito |
|---|---|---|---|
| E01 | Curva de resfriamento real, do ambiente ao cooler | τ real; aderência do modelo | RF08 |
| E02 | Desvio da medição por contato | Erro e atraso contra sonda imersa de referência | — |
| E03 | Perda de pacotes por distância e obstáculo | Percentual de perda; RSSI | RF14 |
| E04 | Recuperação de buffer após período sem rede | Integridade da curva reconstruída | RF05, RNF03 |
| E05 | Jitter de amostragem no ESP32-C3 e no Raspberry Pi 3 | Histograma dos intervalos | RF01, RNF02 |
| E06 | Powerbank sob carga contínua | Ausência de corte por corrente baixa | RNF08 |

E05 sustenta a discussão central da disciplina: contrastar um laço periódico em
microcontrolador sem sistema operacional com o mesmo período sob escalonamento
não determinístico do Linux.

Os requisitos RF12, RF15, RNF01, RNF09 e RNF10 são verificados por inspeção
manual; RNF04 por T01; RNF07 pela própria execução da suíte sem hardware.

## 9. Riscos

| Risco | Mitigação |
|---|---|
| Powerbank corta a saída por corrente baixa | Operação sem *deep sleep*; validação antecipada em E06 |
| Celular alterna para dados móveis por rede sem internet | Manter conexão explicitamente; item do roteiro de apresentação |
| Central sem internet enquanto é ponto de acesso | Cabo Ethernet para manutenção |
| Relógio incorreto — o Pi 3 não tem RTC | Curva calculada em tempo monotônico; `fake-hwclock` para o carimbo absoluto |
| 2,4 GHz atenuado por cooler ou congelador metálico | Buffer no nó (RF05); a atenuação vira resultado medido em E03 |

## 10. Conclusões preliminares

Foram estabelecidos escopo, requisitos e arquitetura. A decisão mais relevante foi
atribuir os papéis dos dois processadores a partir de uma **restrição física**: o
nó acompanha a bebida e é limitado por ter de ser vestível; a central acompanha o
usuário e concentra o que o nó não pode fazer — avisar onde a pessoa está, lembrar
além da memória volátil e calcular sobre a série histórica.

A segunda foi o método de estimativa: reformular o ajuste da curva como regressão
linear no plano $(T,\ dT/dt)$ dispensa solver não linear e torna desnecessário um
segundo sensor para o ambiente, pois a informação já está contida na curva.

**Semana 2:** implementação e validação isolada de cada componente, execução da
suíte automatizada, e revisão por pares via GitHub Issues. Os diagramas de
máquina de estados, sequência e componentes de software serão incorporados nas
entregas seguintes.

## Referências

ESPRESSIF SYSTEMS. **ESP32-C3 Technical Reference Manual**. Versão 1.1. Shanghai:
Espressif Systems, 2023.

MAXIM INTEGRATED. **DS18B20 Programmable Resolution 1-Wire Digital Thermometer**.
Rev. 6. San Jose: Maxim Integrated Products, 2019.

INCROPERA, F. P. *et al.* **Fundamentos de Transferência de Calor e de Massa**.
6. ed. Rio de Janeiro: LTC, 2008.

WATERMAN, A.; ASANOVIĆ, K. (ed.). **The RISC-V Instruction Set Manual, Volume I:
Unprivileged ISA**. Versão 20191213. RISC-V Foundation, 2019.
