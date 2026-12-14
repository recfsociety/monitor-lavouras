<div align="center">

# 🛰 Monitor de Lavouras

**Índice de vegetação (NDVI) do seu talhão com imagens de satélite gratuitas, direto no mapa.**

Desenhe a área → escolha o período → veja o vigor da lavoura e a curva da safra.

[![CI](https://github.com/recfsociety/monitor-lavouras/actions/workflows/ci.yml/badge.svg)](https://github.com/recfsociety/monitor-lavouras/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-amd64%20%7C%20arm64-2496ED?logo=docker&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-0078D6?logo=windows&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-000?logo=apple&logoColor=white)

<img src="docs/tela.png" alt="Tela do Monitor de Lavouras" width="900">
<br><sub>Tela no modo demonstração (dados simulados de um ciclo de soja).</sub>

</div>

## O que faz
- 🗺 **Desenha o talhão** no mapa (polígono ou retângulo) e salva com nome.
- 🛰 **Busca as imagens Sentinel-2** do período, com filtro de nuvens (passagem a cada ~5 dias, resolução de 10 m).
- 🌱 **Calcula o NDVI** só dentro do talhão, já **removendo nuvens e sombras** (camada SCL da ESA).
- 📊 Mostra **NDVI médio, mediana, P10/P90** e **área por classe** (solo exposto, vegetação fraca, moderada, densa).
- 📈 **Série temporal** da safra, onde é só clicar num ponto para ver o mapa daquela data, e exportação em **CSV**.
- 🔌 **Modo demonstração** (`MONITOR_DEMO=1`) para testar sem internet.

## Como rodar

### Opção 1: Docker (Windows, Mac Intel/Apple Silicon e Linux)
```bash
docker run -d -p 8000:8000 --name monitor-lavouras ghcr.io/recfsociety/monitor-lavouras:latest
```
Abra **http://localhost:8000**.

Ou, com o código baixado:
```bash
git clone https://github.com/recfsociety/monitor-lavouras.git
cd monitor-lavouras
docker compose up -d
```

### Opção 2: Atalho de dois cliques
- **Windows:** `iniciar-windows.bat`
- **Mac / Linux:** `iniciar-mac-linux.command`

O atalho usa o Docker se ele estiver aberto. Senão, cria um ambiente Python automaticamente (precisa de Python 3.10+).

### Opção 3: Python
```bash
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

## De onde vêm as imagens
- **Sentinel-2 L2A** (Copernicus / ESA): reflectância de superfície já corrigida da atmosfera.
- Servidas gratuitamente pelo programa **AWS Open Data** e catalogadas pelo **[Earth Search](https://earth-search.aws.element84.com/v1)** (STAC).
- Não precisa de cadastro, chave ou conta. O app lê **só o pedaço da imagem que cobre o talhão** (arquivos COG), então é rápido mesmo com a internet do campo.

**NDVI = (NIR − Vermelho) / (NIR + Vermelho)**, com as bandas B08 e B04.

| NDVI | Leitura |
|---|---|
| < 0,1 | água / sem vegetação |
| 0,1 a 0,2 | solo exposto |
| 0,2 a 0,4 | vegetação fraca, início do ciclo ou estresse |
| 0,4 a 0,6 | vegetação moderada |
| > 0,6 | vegetação densa e vigorosa |

> NDVI é um indicador, não um diagnóstico. Use para achar as manchas e confirme no campo.

## API
| Rota | O que faz |
|---|---|
| `POST /api/cenas` | lista as imagens do período (`geometria`, `inicio`, `fim`, `nuvem_max`) |
| `POST /api/ndvi` | NDVI de uma imagem: PNG colorido, limites e estatísticas |
| `POST /api/serie` | NDVI médio por data (até 16 datas) |
| `GET /api/status` | saúde do serviço |

Documentação interativa em **http://localhost:8000/docs**.

## Desenvolvimento
```bash
pip install -r requirements-dev.txt
pytest -q                      # testes sem internet (inclui leitura de GeoTIFF simulado)
python scripts/teste_real.py   # teste com imagem real do satélite
MONITOR_DEMO=1 uvicorn app.main:app --reload
```

## Créditos
Contém dados modificados do Copernicus Sentinel (ESA). Mapa base © Esri. Licença **MIT**.

<div align="center"><sub>Feito por <a href="https://github.com/recfsociety">Otimar Moura</a> · Rec Inteligent</sub></div>
