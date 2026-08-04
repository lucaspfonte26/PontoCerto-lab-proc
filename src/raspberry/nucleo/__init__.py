"""Núcleo de decisão do PontoCerto — código puro, sem hardware.

Nenhum módulo deste pacote pode importar GPIO, rede ou banco de dados. É essa
regra que permite rodar toda a lógica de decisão numa máquina de desenvolvimento,
sem Raspberry ligado, e é verificada automaticamente por `tests/test_camadas.py`.
"""
