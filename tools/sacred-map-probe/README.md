# Sacred Map Probe

DLL de diagnostico, somente leitura, carregada pelo `sacred-gold-mod-loader`.

Ela exporta na pasta do jogo:

- `sacred_map_probe.log`: posicao viva do heroi e enderecos encontrados;
- `sacred_map_probe_quests.csv`: registro vivo completo de quests;
- `sacred_map_probe_journal.bin`: copia bruta do registro do diario;
- `sacred_map_probe_objects.csv`: objetos da area carregada, com ID interno, setor, coordenadas fisicas e distancia relativa ao heroi;
- `sacred_map_probe_fog_*.bin`: contexto de memoria quando um bloco do fog do save e encontrado na RAM.
- `sacred_map_live.json`: heartbeat atomico com PID e posicao viva do heroi, atualizado quatro vezes por segundo.

O probe nao instala hooks nem escreve em estruturas do jogo.
