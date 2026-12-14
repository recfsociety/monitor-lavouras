"""Monitor de Lavouras — servidor web (FastAPI).

Rodar:  uvicorn app.main:app --port 8000   →  http://localhost:8000
Modo demonstração (sem internet):  MONITOR_DEMO=1
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import ndvi as N

DEMO = os.environ.get("MONITOR_DEMO", "0") == "1"
ESTATICO = Path(__file__).parent / "static"
AREA_MAX_HA = float(os.environ.get("AREA_MAX_HA", "20000"))

app = FastAPI(title="Monitor de Lavouras", version="1.0.0")
_cache: dict[str, dict] = {}


class Area(BaseModel):
    geometria: dict = Field(..., description="Polygon GeoJSON (lon/lat)")

    @field_validator("geometria")
    @classmethod
    def poligono_valido(cls, g):
        if g.get("type") != "Polygon" or not g.get("coordinates") or len(g["coordinates"][0]) < 4:
            raise ValueError("Envie um polígono GeoJSON (type=Polygon) com pelo menos 3 vértices.")
        xs = [p[0] for p in g["coordinates"][0]]
        ys = [p[1] for p in g["coordinates"][0]]
        if not (-180 <= min(xs) <= max(xs) <= 180 and -90 <= min(ys) <= max(ys) <= 90):
            raise ValueError("Coordenadas fora do intervalo lon/lat.")
        lat = (min(ys) + max(ys)) / 2
        ha = (max(xs) - min(xs)) * 111.32 * (max(ys) - min(ys)) * 111.32 * abs(N.math.cos(N.math.radians(lat))) * 100
        if ha > AREA_MAX_HA:
            raise ValueError(f"Área muito grande ({ha:,.0f} ha). Limite: {AREA_MAX_HA:,.0f} ha.")
        return g

    def bbox(self):
        xs = [p[0] for p in self.geometria["coordinates"][0]]
        ys = [p[1] for p in self.geometria["coordinates"][0]]
        return [min(xs), min(ys), max(xs), max(ys)]

    def lat(self):
        b = self.bbox()
        return (b[1] + b[3]) / 2


class Periodo(Area):
    inicio: dt.date
    fim: dt.date
    nuvem_max: float = Field(30, ge=0, le=100)


class PedidoNDVI(Area):
    cena_id: str


def _chave(*partes) -> str:
    return hashlib.sha1(json.dumps(partes, sort_keys=True, default=str).encode()).hexdigest()


def _resolucao(area: Area) -> float:
    """~10 m em áreas pequenas; resolução menor em áreas grandes para a imagem não ficar gigante."""
    b = area.bbox()
    lado = max(b[2] - b[0], b[3] - b[1])
    return max(0.0001, lado / 1600)


def _ndvi(area: Area, cena_id: str, semente: int = 0) -> dict:
    chave = _chave("ndvi", area.geometria, cena_id)
    if chave in _cache:
        return _cache[chave]
    res = _resolucao(area)
    r = N.ndvi_demo(area.geometria, semente, res) if DEMO else N.ndvi_da_cena(cena_id, area.geometria, res)
    out = {
        "cena_id": cena_id,
        "imagem": N.png_base64(N.colorir(r.ndvi)),
        "bounds": [[r.bounds[1], r.bounds[0]], [r.bounds[3], r.bounds[2]]],  # formato Leaflet
        "estatisticas": N.estatisticas(r.ndvi, N.area_pixel_m2(res, area.lat()), r.dentro_px),
    }
    _cache[chave] = out
    return out


def _semente_demo(cena_id: str) -> int:
    """No modo demo, o 'dia do ciclo' vem da data da cena (DEMO_AAAA-MM-DD_n)."""
    try:
        return (dt.date.fromisoformat(cena_id.split("_")[1]) - dt.date(2026, 8, 20)).days % 120
    except (IndexError, ValueError):
        return 0


def _cenas_demo(p: Periodo) -> list[dict]:
    cenas, d, i = [], p.fim, 0
    while d >= p.inicio and len(cenas) < 30:
        nuvem = round((i * 37) % 60 * 0.9, 1)
        if nuvem < p.nuvem_max:
            cenas.append({"id": f"DEMO_{d.isoformat()}_{i}", "data": d.isoformat(), "nuvens": nuvem, "tile": "DEMO"})
        d -= dt.timedelta(days=5)
        i += 1
    return cenas


@app.get("/api/status")
def status():
    return {"ok": True, "demo": DEMO, "fonte": "DEMO" if DEMO else N.STAC_URL, "versao": app.version}


@app.post("/api/cenas")
def cenas(p: Periodo):
    if p.fim < p.inicio:
        raise HTTPException(400, "A data final é anterior à inicial.")
    try:
        lista = _cenas_demo(p) if DEMO else N.buscar_cenas(p.bbox(), p.inicio.isoformat(), p.fim.isoformat(), p.nuvem_max)
    except Exception as e:  # rede, catálogo fora do ar etc.
        raise HTTPException(502, f"Não consegui consultar o catálogo de imagens: {e}")
    return {"cenas": lista}


@app.post("/api/ndvi")
def ndvi(p: PedidoNDVI):
    try:
        return _ndvi(p, p.cena_id, semente=_semente_demo(p.cena_id))
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(502, f"Falha ao ler a imagem: {e}")


@app.post("/api/serie")
def serie(p: Periodo):
    """Média de NDVI do talhão em cada data com imagem disponível (até 16 datas)."""
    lista = cenas(p)["cenas"][:16]

    def um(c):
        try:
            e = _ndvi(p, c["id"], _semente_demo(c["id"]))["estatisticas"]
            return {"data": c["data"], "media": e["media"], "validos_pct": e["validos_pct"], "nuvens": c["nuvens"], "cena_id": c["id"]}
        except Exception as e:
            return {"data": c["data"], "media": None, "erro": str(e)[:120], "cena_id": c["id"]}

    with ThreadPoolExecutor(max_workers=4) as ex:
        pontos = list(ex.map(um, lista))
    return {"serie": sorted(pontos, key=lambda x: x["data"])}


@app.get("/")
def index():
    return FileResponse(ESTATICO / "index.html")


app.mount("/static", StaticFiles(directory=ESTATICO), name="static")
