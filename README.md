# PontoCerto 🍺🌡️

> Monitoramento remoto da temperatura de bebidas, com **previsão** do tempo
> restante até o ponto ideal de consumo.

Projeto da disciplina **PCS3732 — Laboratório de Processadores**, Escola
Politécnica da Universidade de São Paulo.

Um nó sensor preso à lata mede a temperatura continuamente e transmite para uma
central. A central classifica a bebida em relação à faixa ideal, estima **quanto
falta** para ela chegar lá, e avisa no celular e por buzzer/LED/LCD locais.

**Integrantes:** André Dias Terra · Daniel Fialho Caetano da Silva · Lucas Pereira Fontenele

## Arquitetura

```
[DS18B20] --1-Wire--> [ESP32-C3] --HTTP--> [Raspberry Pi 3] --HTTP--> [celular]
           GPIO 4       RISC-V      1 Hz      ARM Cortex-A53             PWA
```

Sistema heterogêneo de dois processadores, com papéis definidos por restrição
física: **o nó acompanha a bebida, a central acompanha o usuário.** O nó é
limitado por ter de ser vestível — pequeno, a bateria, exposto a frio. A central
concentra o que o nó não pode fazer: avisar onde a pessoa está, lembrar além da
memória volátil, e calcular sobre a série histórica.

A central **cria a própria rede Wi-Fi**: o sistema não depende de internet nem de
qualquer infraestrutura externa.

Detalhes em [`docs/relatorio.md`](docs/relatorio.md).

## Organização do repositório

```
├── docs/
│   ├── relatorio.md              documentação do projeto
│   └── diagramas/                fonte .d2 editável + SVG gerado
├── src/
│   ├── esp32/pontocerto_node/    firmware do nó (C++ / Arduino)
│   └── raspberry/                central (Python 3)
│       ├── nucleo/               estados e estimador — código puro, sem hardware
│       ├── infra/                ingestão e persistência
│       ├── drivers/              LCD, buzzer, LED
│       ├── hmi/                  painel local
│       ├── web/                  servidor e aplicação do celular
│       └── ferramentas/          nó virtual, para rodar sem a bancada
├── tests/                        pytest, executável sem hardware
└── LICENSE
```

## Como executar

### Nó sensor (ESP32-C3 SuperMini)

**Fiação:**

| DS18B20 | ESP32-C3 |
|---|---|
| vermelho | 3V3 |
| preto | GND |
| dados (amarelo/branco) | GPIO 4 |

Resistor de **4,7 kΩ entre o GPIO 4 e o 3V3** — o pull-up é obrigatório no 1-Wire.
Alimentação por powerbank na porta USB-C.

**Compilação:** na Arduino IDE, instalar as bibliotecas `OneWire` (Paul
Stoffregen) e `DallasTemperature` (Miles Burton). Selecionar a placa
*ESP32C3 Dev Module* com *USB CDC On Boot* habilitado. Ajustar SSID e senha em
`src/esp32/pontocerto_node/config.h` e gravar.

### Central (Raspberry Pi 3)

```bash
make -f Makefile.hardware verificar   # confere Python, I2C, GPIO e o LCD
make -f Makefile.hardware rede        # cria a rede Wi-Fi do sistema
make -f Makefile.hardware central     # sobe a central
```

Ou, por extenso:

```bash
sudo nmcli device wifi hotspot ssid PontoCerto password pontocerto2026
cd src/raspberry && python3 main.py
```

`make -f Makefile.hardware servico` instala a central no systemd, para ela subir
sozinha no boot — um Raspberry que depende de alguém abrir um terminal é um
ponto de falha a mais no dia da apresentação.

O IP da central aparece no LCD durante a inicialização, e também no terminal.

**Não há dependência a instalar.** O servidor (`http.server`), o banco (`sqlite3`)
e o JSON vêm da biblioteca padrão do Python 3; `gpiozero` e `smbus` já vêm no
Raspberry Pi OS. Isso é deliberado: enquanto é ponto de acesso, o Raspberry fica
sem internet, e cada `pip install` seria uma chance a mais de o sistema não subir
na hora da demonstração. Faltando os pacotes de hardware, os drivers caem sozinhos
em modo simulado e a interface web continua funcionando.

Opções: `--porta`, `--banco`, `--id`, `--verboso`.

### Sem Raspberry e sem ESP32, em qualquer máquina

São **dois terminais**: a central e um nó sensor virtual. O nó virtual fala o
mesmo contrato do firmware pela rede — a central não tem como distinguir os dois.

```bash
make -f Makefile.simulado central   # terminal 1
make -f Makefile.simulado no        # terminal 2
```

Sem `make`, é o mesmo comando escrito por extenso:

```bash
cd src/raspberry && python3 main.py --simulado
cd src/raspberry && python3 -m ferramentas.no_simulado
```

Depois abrir `http://127.0.0.1:8000` no navegador. A lata começa a 25 °C e gela
com constante de tempo de 120 s: em uns três minutos ela atravessa a faixa da
cerveja e o alerta dispara.

O nó virtual gera a curva pela lei de Newton, com os parâmetros na linha de
comando — e como eles são conhecidos, dá para conferir o acerto do estimador:
peça `--tau 300` e veja se a central converge para 300 s.

| Opção | Para quê |
|---|---|
| `--tau` | constante de tempo (s). Lata real no congelador: 900 a 1800 |
| `--inicio` / `--ambiente` | temperatura inicial e do ambiente (°C) |
| `--queda-em N --queda-por M` | derruba a rede em `t=N` por `M` segundos |
| `--sentinela-em N` | simula o sensor desconectando (−127 °C) |
| `--semente` | repete exatamente a mesma curva |
| `--central host:porta` | aponta para outra central |

A queda de rede é o cenário que vale a pena ver: o nó guarda tudo no buffer, e
quando a rede volta ele drena em lotes de 60. A curva do período sem contato
aparece no gráfico no lugar certo, e não amontoada no instante da reconexão.

```bash
python3 -m ferramentas.no_simulado --tau 300 --queda-em 60 --queda-por 90
```

> O estimador precisa de uns 150 s de curva antes de ajustar Newton. Antes disso
> ele extrapola a reta e marca a previsão como **aproximada** — o `~` no LCD e o
> aviso na tela do celular.

### Aplicação no celular

Conectar o celular à rede `PontoCerto` e abrir `http://10.42.0.1:8000`.

> O Android avisa que a rede não tem acesso à internet e pode voltar sozinho para
> os dados móveis. É preciso escolher **manter conectado**.

### Testes

```bash
pytest
```

276 testes, **nenhum requer hardware**. Cobrem validação e filtragem, máquina de
estados e histerese, estimador (contra curva sintética de parâmetros conhecidos),
reconstrução da linha do tempo, contagem de perda, persistência, rotas HTTP e a
regra de que `nucleo/` não importa GPIO, rede nem banco — essa última verificada
por análise sintática, para não depender de disciplina.

Há dois testes ponta a ponta que sobem a central de verdade e fazem o papel do nó
sensor por HTTP: um resfriamento completo de 10 minutos atravessando as duas
fronteiras da faixa, e uma queda de rede com dreno de buffer.

## Diagramas

Os diagramas são feitos em [D2](https://d2lang.com/), com a fonte versionada
junto do SVG:

```bash
d2 docs/diagramas/arquitetura-blocos.d2 docs/diagramas/arquitetura-blocos.svg
```

## Estado do desenvolvimento

| Semana | Entrega | Situação |
|---|---|---|
| 1 | Estruturação: requisitos, arquitetura, diagrama de blocos | ✅ |
| 2 | Componentes implementados e testados isoladamente; revisão por pares | ✅ código e testes · ⏳ revisão por pares |
| 3 | Integração e evidências experimentais | ⏳ |
| 4 | Relatório final e apresentação | ⏳ |

## Licença

GNU General Public License v3.0 — ver [LICENSE](LICENSE).
