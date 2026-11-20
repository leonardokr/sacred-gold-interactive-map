# Sacred Gold Interactive Map

Aplicação local para consultar o mapa de Sacred Gold e editar arquivos de campanha (`.PAK`). O projeto reúne o mapa interativo e o editor de save para que ambos usem o mesmo parser e o mesmo sistema de coordenadas.

## Recursos

- Mapa interativo com busca e filtros.
- Visualização do progresso da campanha a partir do save.
- Edição dos dados suportados do personagem e do mapa.
- Teleporte por coordenada ou marcador.
- Salvamento direto com backup ou exportação para outro arquivo.
- Telemetria opcional do jogo pelo `sacred-map-probe`.

## Executar

Requer Python 3.10 ou superior.

```powershell
python main.py
```

A aplicação abre em `http://127.0.0.1:8080`.

## Estrutura

- `main.py`: ponto de entrada.
- `server.py`: servidor HTTP e APIs.
- `save_parser.py`: leitura dos dados usados pelo mapa.
- `save_editor/`: leitura, edição e gravação dos saves.
- `map_projection.py`: conversão de coordenadas.
- `data/`: catálogos, cache de tiles e arquivos gerados.
- `web/`: interface do mapa e do editor.
- `tools/sacred-map-probe/`: mod de telemetria e diagnóstico.
