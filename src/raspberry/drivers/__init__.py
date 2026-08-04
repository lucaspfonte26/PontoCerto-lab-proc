"""Drivers dos periféricos da Freenove Projects Board.

Uma classe por periférico, no padrão que o grupo já usa desde a aula10.

Todo driver aceita `simulado=True` e cai sozinho nesse modo quando a biblioteca
de hardware não está disponível. Não é conveniência: é o que permite subir a
central inteira numa máquina de desenvolvimento e rodar o teste ponta a ponta sem
Raspberry — e o que impede o sistema de morrer no arranque porque um cabo do I2C
estava solto.
"""
