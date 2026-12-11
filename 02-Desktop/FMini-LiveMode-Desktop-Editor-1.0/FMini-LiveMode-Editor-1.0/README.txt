FMini Live Mode - Editor | 1.0
By Ivander Nogueira - versao 1.0
Base: FMini-1 by Guilherme Ruppert (https://github.com/ruppert/fmini-1).
Atualizador adaptado do instalador IN00.5 e FMini-1, com codigo original
Copyright (C) 2026 Leo Kuroshita, Hugelton Instruments. GPL-3.0-only.
Licenca do prototipo preservada em LICENSE. Logo original do projeto.

COMO TESTAR
1. Extraia todo o ZIP. Feche o editor HTML, DAWs e o Manager anterior.
2. Conecte somente um SMK-37 por USB, no modo normal do synth.
3. Execute TESTAR.bat; requer Python 3.12 e as dependencias ja instaladas.
4. Clique Conectar. O aplicativo encontra as portas de entrada e saida
   automaticamente. Aguarde a leitura inicial e o status Conectado.
5. Na aba Parametros, escolha o preset 000-199. O nome exibido vem da
   memoria do dispositivo (comando 85). O campo permite renomear (ate 12
   letras, numeros, espacos ou hifen). Acentos sao convertidos ao salvar.
6. O icone de disquete salva o preset ativo apos confirmacao. O aplicativo
   verifica o slot atual antes de gravar, exige confirmacao do firmware e
   rele o nome. O asterisco indica mudancas detectadas desde a leitura de
   referencia, nao e uma garantia absoluta de igualdade com o flash (em
   especial apos conectar com um timbre ja editado ou salvar fisicamente).
7. A seta para baixo (Importar) carrega o patch e parametros de timbre suportados de
   um JSON individual do Editor V1.4 na edicao atual, sem gravar no flash.
   Nao importa configuracoes globais, oitava ou master; o formato V1.4 nao
   inclui o Release independente do filtro. Use Salvar para gravar.
8. Na aba Atualizacoes, faca backup dos 200 presets salvos em arquivo .bkp
   (formato do Editor V1.4, fmini1bkp:1, protocolo 4). O arquivo so e salvo
   quando os 200 registros forem recebidos e validados. Nao inclui todos
   os objetos globais do backup mais abrangente do instalador IN00.5.
9. Restaurar backup sobrescreve os 200 slots, exige confirmacao no PC e
   YES no controlador. Faca backup antes. Uma falha pode causar restauracao
   parcial; nao desconecte o USB. Use timbres de teste para validar primeiro.
10. Atualizacao: escolha um FWSC do SMK-37 Pro_900 com loader FMini e CRC
    valido. O backup e opcional: o aviso permite fazer backup, continuar
    a atualizacao ou cancelar. Nao toque no controlador durante a atualizacao.
    O atualizador pode ser iniciado mesmo sem sessao de edicao; exige
    identidade USB SMK-37 Pro_900 antes de enviar o comando de upgrade.
    A funcao Retomar somente reconhece a identidade OTA do modelo correto;
    nao garante recuperacao de um equipamento que nao enumera via USB.
    Atualizador nativo EXPERIMENTAL: ainda nao testado em hardware. Para
    instalacoes criticas, prefira o instalador IN00.5 ja utilizado.
    Mantenha firmware anterior, backup e plano de recuperacao disponiveis.
11. Ctrl+Shift+D abre Diagnostico avancado, sem botao na tela principal.
12. COMPILAR.bat testa e gera dist/FMini-LiveMode-Editor-1.0.exe no Windows,
    se o PyInstaller concluir. O EXE nao exige instalacao pelo usuario;
    pode haver aviso SmartScreen por ausencia de assinatura digital.

LIMITES / VALIDACAO
Firmware IN.02.3 nao modificado. Motor MIDI 0.6 mantido e estendido com
master, selecao e operacoes serializadas. Ajustes de knobs continuam com
WATCH e sinal Qt bloqueado durante retorno. Evite girar controles fisicos
simultaneamente com operacoes de gravacao, importacao, backup e OTA.
Master 0-100%; volume do preset 0-127 (limites DESC). Volume do preset
movido do Controllers para o cabecalho; 62 destinos unicos incluindo master.
46 testes automatizados passaram em Linux, incluindo confirmacao de escrita,
validacao de backup/restore simulado e verificacao de comandos OTA.
O FWSC real IN.02.3 foi aceito e uma copia corrompida foi rejeitada.
Interface PySide6, hardware, atualizacao real e EXE Windows nao validados
neste ambiente; nao distribuir como release final ainda.

ICONE - REVISAO VISUAL 0.7 (MONOGRAMA FM COM CONTORNO)
Arte original enviada pelo usuario: assets/LiveMode-original.webp.
Contorno cinza e transparencia originais preservados. Apenas margens
transparentes removidas; monograma centralizado em tela quadrada
transparente de 976 x 976, sem redesenho ou distorcao.
assets/LiveMode.ico inclui 16, 24, 32, 48, 64, 128 e 256 pixels.
O executavel e a janela usam o mesmo ICO. A logo do rodape e a arte
de pasta permanecem inalteradas. Recompile pelo COMPILAR.bat no Windows.
Codigo e firmware nao alterados.

REVISAO 0.7.1 - EXPORTACAO INDIVIDUAL
Na aba Parametros, a seta para cima ao lado da seta de importacao
exporta o preset ativo em arquivo JSON. O nome vem do campo editavel
e o timbre vem de uma leitura atual do controlador, incluindo edicoes
ainda nao salvas. Nao grava flash nem muda o slot. Aguarde os ajustes
pendentes e nao toque nos controles durante a exportacao. O Manager
compara duas leituras e verifica o slot antes, durante e depois;
interrompe a exportacao se detectar inconsistencias.
O arquivo inclui patch de 32 bytes, parametros de pista, oitava e
filter_release (extensao opcional da IN.02.3), sem globais. Na importacao
o Manager restaura o patch, parametros de timbre editaveis e Release,
sem alterar master, globais, oitava ou slot. O HTML V1.4 ignora a nova
extensao de Release. Para preservar todos os registros salvos, use o
backup .bkp de 200 presets. A exportacao nao substitui esse backup.
O firmware e o icone FM com contorno permanecem intactos.
52 testes automatizados aprovados, incluindo 6 novos testes.
Interface Qt real, comunicacao fisica e EXE Windows nao testados aqui.

REVISAO 0.7.2 - ARP, INTERFACE E MIGRACAO
- Cabecalho FMini Live Mode - Editor; creditos e versao.
- Seta para cima exporta, seta para baixo importa. O fluxo de importacao
  existente (nome no campo editavel, parametros em RAM, salvar manualmente)
  nao foi alterado.
- MODE e RATE mostram as tabelas N_AMODE e N_DIV da IN.02.3. RATE segue
  DIV_ORDER, sem mudar os indices enviados por MIDI. GATE mostra o
  percentual (v*100+63)/127, com divisao inteira, igual ao visor.
- HOLD usa P_AHOLD, indice 23 (0/1), sincronizado por SET e WATCH.
  E um controle temporario: a IN.02.3 reseta HOLD ao carregar um preset
  e nao o grava no registro; por isso importar nao modifica HOLD e a
  mudanca isolada nao marca o preset como sujo.
- Firmware original sem extensao Live Mode: modo somente atualizacao,
  identificado pelo handshake OTA (identidade e checksum). A edicao e
  a restauracao permanecem bloqueadas nesse modo. Backup por leitura
  de 200 slots disponivel se INFO anuncia protocolo 4 com suporte a
  presets; se a leitura falhar, nenhum backup incompleto e gravado.
- A atualizacao pode ser iniciada sem conectar no Editor; o atualizador
  procura o controlador e confirma o modelo antes da transferencia.
  Mantem CRC, identificacao do loader, confirmacao e opcao Retomar.
- Firmware IN.02.3 e icone oficial FM com contorno inalterados.

TESTE FISICO RECOMENDADO (ainda nao realizado)
1. Com IN.02.3, confira setas, cabecalho, todos os modos e rates do ARP,
   GATE no visor e no Editor e HOLD nos dois sentidos.
2. Faca backup em arquivo, compare o arquivo exportado/importado e
   mantenha instalador HTML IN00.5 e firmware anterior disponiveis.
3. Na aba Atualizacoes, selecione um FWSC valido e confirme que o botao
   Atualizar esta liberado sem backup. Teste Cancelar, sem gravar.
4. Se tiver equipamento de teste e recuperacao validada, instale a
   versao original Ruppert pelo metodo conhecido, feche o navegador,
   conecte no Editor e confira o modo Atualizacao, versao e modelo.
   Teste backup se habilitado. A migracao real pelo atualizador nativo
   permanece experimental. Nao use em equipamento principal sem plano
   de recuperacao.
5. Execute COMPILAR.bat no Windows. O EXE nao foi gerado em Linux.
66 testes automatizados aprovados; veja validacao-0.7.2.txt.

CORRECAO WINDOWS - 0.7.2
Leitura e escrita de texto nos testes com UTF-8 explicito; PYTHONUTF8=1 nos dois BATs.
66/66 testes passaram com locale ASCII e novamente com leitura implicita CP1252 simulada.
Nenhum codigo funcional alterado; EXE Windows e hardware nao testados.

VERSAO 1.0 - 2026-12-07
Base funcional 0.7.2 Windows Fix. Apenas identificacao visual, nome de EXE e empacotamento atualizados. As notas de revisao anteriores permanecem historicas. O atualizador integrado ainda requer validacao fisica. Firmware Live Mode 1.0 usa o mesmo binario IN.02.3 e os mesmos IDs de protocolo.
