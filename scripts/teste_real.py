"""Teste com imagens REAIS do Sentinel-2 (precisa de internet).

Uso: python scripts/teste_real.py
Consulta uma lavoura perto de Costa Rica/MS nos últimos 120 dias e calcula o NDVI da imagem mais limpa.
"""
import datetime as dt
import sys
import time

sys.path.insert(0, ".")
from app import ndvi as N  # noqa: E402

AREA = {"type": "Polygon", "coordinates": [[[-53.140, -18.548], [-53.122, -18.548], [-53.122, -18.562],
                                             [-53.140, -18.562], [-53.140, -18.548]]]}
fim = dt.date.today()
ini = fim - dt.timedelta(days=120)
t0 = time.time()
cenas = N.buscar_cenas([-53.140, -18.562, -53.122, -18.548], ini.isoformat(), fim.isoformat(), nuvem_max=60)
print(f"{len(cenas)} cenas encontradas em {time.time() - t0:.1f}s")
assert cenas, "nenhuma cena encontrada"
melhor = min(cenas, key=lambda c: c["nuvens"])
print("cena:", melhor)
t0 = time.time()
r = N.ndvi_da_cena(melhor["id"], AREA)
e = N.estatisticas(r.ndvi, N.area_pixel_m2(0.0001, -18.55), r.dentro_px)
print(f"NDVI médio {e['media']} · área {e['area_ha']} ha · sem nuvem {e['validos_pct']}% · {time.time() - t0:.1f}s")
assert e["area_ha"] > 100, e
assert e["media"] is None or -1 <= e["media"] <= 1
print("OK")
