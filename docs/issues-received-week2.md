# Issues Received
## Feedback - Grupo AB
Projeto já bem encaminhado, com temática de destaque por envolver uma espécie atípica de sensor dentre os outros do laboratório.

Sugestão: determinado o requisito RF15 ("Exibir o endereço da central"), seria interessante incorporar, além da exibição durante a inicialização especificada como critério de aceite, alguma forma de engatilhar manualmente a exibição no LCD ou determinar que a exibição seja contínua, de modo que, no cenário em que um novo cliente queira se conectar à central, isso possa ocorrer sem interferência sobre o primeiro cliente (tanto exigir que este compartilhe informações com aquele ou interromper a sua conexão para que haja re-exibição do IP).

## Feedback 1 - grupo AD
- Sugestão de adicionar autenticação às rotas para impedir alterações por dispositivos não autorizados.
- Seria interessante estabelecer um erro máximo aceitável para a estimativa do tempo até a temperatura ideal e validar isso experimentalmente.
- Para avaliação, definir como a temperatura externa da lata será comparada à temperatura real da bebida e qual erro será considerado aceitável.
- Incluir um "manual do usuário" explicando como utilizar o dispositivo na bebida

## Lab Proc feedback do grupo R
Integrantes do nosso grupo:
Integrante 1: Caique Granja Maia NUSP 1: 12555572
Integrante 2: João Ricardo Rodrigues Ribeiro NUSP 2: 14582802
Integrante 3: Stephanie Pedrazza Grunwald NUSP 3: 11233522

Feedback:

Adicionar notificação nativa no navegador/celular quando a bebida atingir o ponto ideal
Hoje o aviso depende basicamente da interface aberta. Uma notificação via API do navegador deixaria o alerta mais confiável quando a interface estiver em segundo plano. Isso também reforça o requisito de alertar o usuário na chegada ao ponto.

Notificar também ao entrar em risco de congelamento
Já existe distinção de estado para "GELADA_DEMAIS" no sistema, então vale espelhar isso com uma notificação diferente da de “pronta para beber”.

Projeto físico
Cuidado onde forem posicionar o sensor de temperatura. Talvez a coleta de temperatura fique um pouco imprecisa caso sem querer tenha algum material isolante entre o sensor e a bebida.