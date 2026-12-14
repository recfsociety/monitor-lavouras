"""Busca de cenas Sentinel-2 e cálculo de NDVI para uma área (talhão).

Fonte das imagens: Sentinel-2 L2A (Copernicus/ESA), servidas gratuitamente pela
AWS Open Data e catalogadas pelo STAC "Earth Search" da Element 84.
"""
from __future__ import annotations

import base64
import io
import math
import os
from dataclasses import dataclass

import numpy as np
from PIL import Image

STAC_URL = os.environ.get("STAC_URL", "https://earth-search.aws.element84.com/v1")
COLECAO = "sentinel-2-l2a"

# Classes SCL (Scene Classification) consideradas válidas: vegetação, solo, água, não classificado
SCL_VALIDAS = (4, 5, 6, 7)

# Faixas de interpretação do NDVI usadas no app
CLASSES = [
    ("Água / sem vegetação", -1.0, 0.1, "#3b6fd1"),
    ("Solo exposto", 0.1, 0.2, "#b5651d"),
    ("Vegetação fraca", 0.2, 0.4, "#e8c547"),
    ("Vegetação moderada", 0.4, 0.6, "#8bd346"),
    ("Vegetação densa", 0.6, 1.01, "#1f9e46"),
]

# Paleta contínua (NDVI -0.2 → 1.0): marrom → amarelo → verde-escuro
_PALETA = [
    (-0.2, (120, 70, 30)),
    (0.1, (181, 101, 29)),
    (0.25, (232, 197, 71)),
    (0.45, (139, 211, 70)),
    (0.65, (46, 160, 70)),
    (0.85, (10, 90, 40)),
    (1.0, (5, 60, 28)),
]


# ---------------------------------------------------------------- cálculo puro (testável)

def calcular_ndvi(red: np.ndarray, nir: np.ndarray) -> np.ndarray:
    """NDVI = (NIR - RED) / (NIR + RED), com divisão protegida (resultado NaN onde não dá)."""
    red = red.astype("float32")
    nir = nir.astype("float32")
    soma = nir + red
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = np.where(soma > 0, (nir - red) / soma, np.nan)
    return np.clip(ndvi, -1, 1).astype("float32")


def mascara_nuvens(scl: np.ndarray) -> np.ndarray:
    """True onde o pixel é válido (sem nuvem, sombra, neve ou falha)."""
    return np.isin(scl, SCL_VALIDAS)


def colorir(ndvi: np.ndarray) -> np.ndarray:
    """Converte NDVI em imagem RGBA (transparente onde é NaN)."""
    xs = np.array([p[0] for p in _PALETA], dtype="float32")
    cores = np.array([p[1] for p in _PALETA], dtype="float32")
    v = np.nan_to_num(np.clip(ndvi, xs[0], xs[-1]), nan=xs[0])
    rgba = np.zeros(ndvi.shape + (4,), dtype="uint8")
    for c in range(3):
        rgba[..., c] = np.interp(v, xs, cores[:, c]).astype("uint8")
    rgba[..., 3] = np.where(np.isnan(ndvi), 0, 255)
    return rgba


def png_base64(rgba: np.ndarray) -> str:
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def estatisticas(ndvi: np.ndarray, area_px_m2: float = 100.0, dentro_px: int | None = None) -> dict:
    """Média, mediana, percentis e distribuição por classe dos pixels válidos.

    dentro_px = total de pixels do talhão (inclusive os cobertos por nuvem); por padrão, a imagem inteira.
    """
    validos = ndvi[~np.isnan(ndvi)]
    total = int(dentro_px if dentro_px else ndvi.size)
    if validos.size == 0:
        return {"validos_pct": 0.0, "media": None, "mediana": None, "p10": None, "p90": None,
                "area_ha": round(total * area_px_m2 / 10000, 2), "classes": []}
    classes = []
    for nome, lo, hi, cor in CLASSES:
        n = int(((validos >= lo) & (validos < hi)).sum())
        classes.append({"nome": nome, "cor": cor, "pct": round(100 * n / validos.size, 1),
                        "area_ha": round(n * area_px_m2 / 10000, 2)})
    return {
        "validos_pct": round(100 * validos.size / total, 1),
        "media": round(float(validos.mean()), 3),
        "mediana": round(float(np.median(validos)), 3),
        "p10": round(float(np.percentile(validos, 10)), 3),
        "p90": round(float(np.percentile(validos, 90)), 3),
        "area_ha": round(total * area_px_m2 / 10000, 2),
        "classes": classes,
    }


def escala_offset(asset_extra: dict, propriedades: dict) -> tuple[float, float]:
    """Escala/offset para converter DN em reflectância.

    Usa os metadados do asset (raster:bands) quando existem; senão aplica a regra da ESA:
    a partir da baseline 04.00 (jan/2022) as imagens L2A têm offset de -1000 DN.
    """
    bandas = (asset_extra or {}).get("raster:bands") or []
    if bandas and "scale" in bandas[0]:
        return float(bandas[0].get("scale", 0.0001)), float(bandas[0].get("offset", 0.0))
    baseline = str(propriedades.get("s2:processing_baseline", "00.00"))
    try:
        novo = float(baseline) >= 4.0
    except ValueError:
        novo = False
    return 0.0001, (-0.1 if novo else 0.0)


# ---------------------------------------------------------------- acesso às imagens

@dataclass
class Resultado:
    ndvi: np.ndarray
    bounds: tuple[float, float, float, float]  # oeste, sul, leste, norte (graus)
    dentro_px: int = 0  # pixels dentro do talhão (com ou sem nuvem)


def _cliente():
    from pystac_client import Client
    return Client.open(STAC_URL)


def buscar_cenas(bbox, inicio: str, fim: str, nuvem_max: float = 30, limite: int = 40) -> list[dict]:
    busca = _cliente().search(
        collections=[COLECAO], bbox=bbox, datetime=f"{inicio}/{fim}",
        query={"eo:cloud_cover": {"lt": nuvem_max}}, max_items=limite,
    )
    cenas = []
    for item in busca.items():
        cenas.append({
            "id": item.id,
            "data": item.datetime.date().isoformat() if item.datetime else item.properties.get("datetime", "")[:10],
            "nuvens": round(float(item.properties.get("eo:cloud_cover", 0)), 1),
            "tile": item.properties.get("grid:code") or item.properties.get("s2:mgrs_tile", ""),
        })
    # uma cena por data (a de menos nuvem), da mais recente para a mais antiga
    por_data: dict[str, dict] = {}
    for c in cenas:
        if c["data"] not in por_data or c["nuvens"] < por_data[c["data"]]["nuvens"]:
            por_data[c["data"]] = c
    return sorted(por_data.values(), key=lambda c: c["data"], reverse=True)


def _item(cena_id: str):
    itens = list(_cliente().search(collections=[COLECAO], ids=[cena_id]).items())
    if not itens:
        raise ValueError(f"Cena não encontrada: {cena_id}")
    return itens[0]


def ndvi_da_cena(cena_id: str, geometria: dict, resolucao_graus: float = 0.0001) -> Resultado:
    """Lê RED, NIR e SCL só da janela da área, calcula NDVI, mascara nuvens e recorta pelo polígono."""
    import rasterio
    from rasterio import features
    from rasterio.enums import Resampling
    from rasterio.warp import reproject, transform_geom
    from rasterio.windows import from_bounds
    from rasterio.transform import from_origin

    item = _item(cena_id)
    env = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES",
               GDAL_HTTP_MAX_RETRY="3", GDAL_HTTP_RETRY_DELAY="1", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF")

    xs = [p[0] for anel in geometria["coordinates"] for p in anel]
    ys = [p[1] for anel in geometria["coordinates"] for p in anel]
    oeste, leste, sul, norte = min(xs), max(xs), min(ys), max(ys)

    with rasterio.Env(**env):
        a_red, a_nir, a_scl = item.assets["red"], item.assets["nir"], item.assets["scl"]
        with rasterio.open(a_red.href) as src:
            crs = src.crs
            geom_utm = transform_geom("EPSG:4326", crs, geometria)
            gx = [p[0] for anel in geom_utm["coordinates"] for p in anel]
            gy = [p[1] for anel in geom_utm["coordinates"] for p in anel]
            janela = from_bounds(min(gx) - 20, min(gy) - 20, max(gx) + 20, max(gy) + 20, src.transform)
            janela = janela.round_offsets().round_lengths()
            limites_utm = rasterio.windows.bounds(janela, src.transform)
            tr = src.window_transform(janela)
            red = src.read(1, window=janela, boundless=True, fill_value=0)
        with rasterio.open(a_nir.href) as src:  # mesma grade de 10 m
            nir = src.read(1, window=from_bounds(*limites_utm, src.transform), boundless=True, fill_value=0,
                           out_shape=red.shape, resampling=Resampling.nearest)
        with rasterio.open(a_scl.href) as src:  # 20 m → reamostrada para 10 m
            scl = src.read(1, window=from_bounds(*limites_utm, src.transform), boundless=True, fill_value=0,
                           out_shape=red.shape, resampling=Resampling.nearest)

    esc_r, off_r = escala_offset(a_red.extra_fields, item.properties)
    esc_n, off_n = escala_offset(a_nir.extra_fields, item.properties)
    refl_red = red.astype("float32") * esc_r + off_r
    refl_nir = nir.astype("float32") * esc_n + off_n
    ndvi = calcular_ndvi(np.clip(refl_red, 0, None), np.clip(refl_nir, 0, None))
    ndvi[(red == 0) | (nir == 0) | ~mascara_nuvens(scl)] = np.nan

    dentro = features.geometry_mask([geom_utm], out_shape=ndvi.shape, transform=tr, invert=True, all_touched=False)
    ndvi[~dentro] = np.nan

    # reprojeta para lat/lon para encaixar certinho no mapa
    largura = max(1, int(math.ceil((leste - oeste) / resolucao_graus)))
    altura = max(1, int(math.ceil((norte - sul) / resolucao_graus)))
    destino = np.full((altura, largura), np.nan, dtype="float32")
    reproject(ndvi, destino, src_transform=tr, src_crs=crs, src_nodata=np.nan,
              dst_transform=from_origin(oeste, norte, resolucao_graus, resolucao_graus), dst_crs="EPSG:4326",
              dst_nodata=np.nan, resampling=Resampling.nearest)
    dentro_dst = features.geometry_mask([geometria], out_shape=destino.shape, invert=True,
                                        transform=from_origin(oeste, norte, resolucao_graus, resolucao_graus))
    destino[~dentro_dst] = np.nan
    return Resultado(ndvi=destino, bounds=(oeste, sul, leste, norte), dentro_px=int(dentro_dst.sum()))


def area_pixel_m2(resolucao_graus: float, lat: float) -> float:
    m = 111_320.0
    return (resolucao_graus * m) * (resolucao_graus * m * math.cos(math.radians(lat)))


# ---------------------------------------------------------------- modo demonstração (sem internet)

def ndvi_demo(geometria: dict, semente: int = 0, resolucao_graus: float = 0.0001) -> Resultado:
    """Gera um talhão sintético (linhas de plantio + manchas) para testar o app sem internet."""
    from rasterio import features
    from rasterio.transform import from_origin

    xs = [p[0] for anel in geometria["coordinates"] for p in anel]
    ys = [p[1] for anel in geometria["coordinates"] for p in anel]
    oeste, leste, sul, norte = min(xs), max(xs), min(ys), max(ys)
    w = max(8, int(math.ceil((leste - oeste) / resolucao_graus)))
    h = max(8, int(math.ceil((norte - sul) / resolucao_graus)))
    rng = np.random.default_rng(semente)
    yy, xx = np.mgrid[0:h, 0:w]
    # ciclo de soja simulado: semente = dia do ciclo (0–120) → NDVI sobe até ~dia 70 e cai na colheita
    fase = 0.12 + 0.68 * math.exp(-(((semente % 120) - 70) / 32.0) ** 2)
    base = fase + 0.04 * np.sin(xx / 2.0) + 0.08 * np.cos(yy / 23.0 + xx / 41.0)
    for _ in range(4):
        cx, cy, r = rng.integers(0, w), rng.integers(0, h), rng.integers(6, max(7, min(w, h) // 3))
        base -= 0.35 * np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * r * r))
    ndvi = np.clip(base + rng.normal(0, 0.03, base.shape), -0.1, 0.92).astype("float32")
    dentro = features.geometry_mask([geometria], out_shape=ndvi.shape,
                                    transform=from_origin(oeste, norte, resolucao_graus, resolucao_graus), invert=True)
    ndvi[~dentro] = np.nan
    return Resultado(ndvi=ndvi, bounds=(oeste, sul, leste, norte), dentro_px=int(dentro.sum()))
