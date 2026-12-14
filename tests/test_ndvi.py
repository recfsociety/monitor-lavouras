"""Testes sem internet: cálculo, máscara de nuvens, leitura de GeoTIFF (simulado) e API em modo demo."""
import importlib
import types

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds

from app import ndvi as N


def test_calcular_ndvi_valores():
    red = np.array([[0.1, 0.3, 0.0]])
    nir = np.array([[0.5, 0.3, 0.0]])
    r = N.calcular_ndvi(red, nir)
    assert r[0, 0] == pytest.approx(0.6667, abs=1e-3)
    assert r[0, 1] == pytest.approx(0.0)
    assert np.isnan(r[0, 2])


def test_mascara_nuvens():
    scl = np.array([4, 5, 6, 7, 3, 8, 9, 10, 11, 0])
    assert N.mascara_nuvens(scl).tolist() == [True] * 4 + [False] * 6


def test_escala_offset():
    assert N.escala_offset({"raster:bands": [{"scale": 0.0001, "offset": -0.1}]}, {}) == (0.0001, -0.1)
    assert N.escala_offset({}, {"s2:processing_baseline": "05.10"}) == (0.0001, -0.1)
    assert N.escala_offset({}, {"s2:processing_baseline": "03.01"}) == (0.0001, 0.0)


def test_estatisticas_e_classes():
    nd = np.array([[0.05, 0.15, 0.3, 0.5, 0.8, np.nan]], dtype="float32")
    e = N.estatisticas(nd, area_px_m2=100)
    assert e["validos_pct"] == pytest.approx(83.3, abs=0.1)
    assert sum(c["pct"] for c in e["classes"]) == pytest.approx(100, abs=0.5)
    assert N.estatisticas(np.full((2, 2), np.nan))["media"] is None


def test_colorir_transparente():
    rgba = N.colorir(np.array([[0.8, np.nan]], dtype="float32"))
    assert rgba.shape == (1, 2, 4) and rgba[0, 0, 3] == 255 and rgba[0, 1, 3] == 0
    assert N.png_base64(rgba).startswith("data:image/png;base64,")


@pytest.fixture
def cena_falsa(tmp_path, monkeypatch):
    """Cria RED/NIR (10 m) e SCL (20 m) em UTM 22S com uma 'nuvem' no canto, como uma cena real."""
    crs, x0, y0 = "EPSG:32722", 300000.0, 7950000.0
    perfil = dict(driver="GTiff", dtype="uint16", count=1, crs=crs)
    red = np.full((200, 200), 1000 + 400, "uint16")   # refl 0.04 (com offset -0.1)
    nir = np.full((200, 200), 1000 + 4000, "uint16")  # refl 0.40 → NDVI ≈ 0.818
    scl = np.full((100, 100), 4, "uint8")
    scl[:30, :30] = 9                                   # nuvem
    arqs = {}
    for nome, arr, res in (("red", red, 10), ("nir", nir, 10), ("scl", scl, 20)):
        p = tmp_path / f"{nome}.tif"
        with rasterio.open(p, "w", width=arr.shape[1], height=arr.shape[0], transform=from_origin(x0, y0, res, res),
                           **{**perfil, "dtype": arr.dtype.name}) as dst:
            dst.write(arr, 1)
        arqs[nome] = str(p)
    asset = lambda h: types.SimpleNamespace(href=h, extra_fields={"raster:bands": [{"scale": 0.0001, "offset": -0.1}]})
    item = types.SimpleNamespace(assets={k: asset(v) for k, v in arqs.items()}, properties={"s2:processing_baseline": "05.10"})
    monkeypatch.setattr(N, "_item", lambda _id: item)
    oeste, sul, leste, norte = transform_bounds(crs, "EPSG:4326", x0, y0 - 2000, x0 + 2000, y0)
    return oeste, sul, leste, norte


def test_ndvi_da_cena_com_geotiff(cena_falsa):
    oeste, sul, leste, norte = cena_falsa
    dx, dy = (leste - oeste), (norte - sul)
    # talhão cobrindo o quadrante noroeste (onde está a nuvem) e um pouco além
    poli = {"type": "Polygon", "coordinates": [[
        [oeste + 0.05 * dx, norte - 0.05 * dy], [oeste + 0.6 * dx, norte - 0.05 * dy],
        [oeste + 0.6 * dx, norte - 0.6 * dy], [oeste + 0.05 * dx, norte - 0.6 * dy], [oeste + 0.05 * dx, norte - 0.05 * dy]]]}
    r = N.ndvi_da_cena("X", poli)
    validos = r.ndvi[~np.isnan(r.ndvi)]
    assert validos.size > 100
    assert float(np.median(validos)) == pytest.approx(0.818, abs=0.01)
    frac_validos = validos.size / r.ndvi.size
    assert 0.3 < frac_validos < 0.98, frac_validos   # parte coberta pela "nuvem" foi mascarada
    assert r.bounds[0] == pytest.approx(poli["coordinates"][0][0][0])


def test_api_demo(monkeypatch):
    monkeypatch.setenv("MONITOR_DEMO", "1")
    import app.main as M
    M = importlib.reload(M)
    from fastapi.testclient import TestClient
    c = TestClient(M.app)
    assert c.get("/api/status").json()["demo"] is True
    g = {"type": "Polygon", "coordinates": [[[-53.14, -18.56], [-53.12, -18.56], [-53.12, -18.54], [-53.14, -18.54], [-53.14, -18.56]]]}
    cenas = c.post("/api/cenas", json={"geometria": g, "inicio": "2026-08-01", "fim": "2026-12-01", "nuvem_max": 40}).json()["cenas"]
    assert cenas
    r = c.post("/api/ndvi", json={"geometria": g, "cena_id": cenas[0]["id"]}).json()
    assert r["imagem"].startswith("data:image/png") and r["estatisticas"]["media"] is not None
    s = c.post("/api/serie", json={"geometria": g, "inicio": "2026-08-01", "fim": "2026-12-01", "nuvem_max": 40}).json()["serie"]
    assert len(s) >= 3 and all(p["media"] is not None for p in s)
    ruim = c.post("/api/cenas", json={"geometria": {"type": "Point", "coordinates": [0, 0]}, "inicio": "2026-01-01", "fim": "2026-02-01"})
    assert ruim.status_code == 422
    assert c.get("/").status_code == 200
