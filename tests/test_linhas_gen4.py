# -*- coding: utf-8 -*-
"""
Testes da ferramenta Linhas -> Geração 4 / G5, com linhas FICTÍCIAS geradas na hora.

    pip install pytest pyproj
    pytest -q
"""
import json
import math
import os
import sys
import xml.etree.ElementTree as ET
import zipfile

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from conversor_oc.core import linhas_gen4 as lg  # noqa: E402
from conversor_oc.core.conversor import WGS84_WKT, fabrica_pyproj  # noqa: E402
from conversor_oc.core.ext import shapefile  # noqa: E402

NS = {'d': 'urn:schemas-johndeere-com:Setup'}
UTM22S = ('PROJCS["SIRGAS_2000_UTM_Zone_22S",GEOGCS["GCS_SIRGAS_2000",DATUM["D_SIRGAS_2000",'
          'SPHEROID["GRS_1980",6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],'
          'UNIT["Degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],'
          'PARAMETER["False_Easting",500000.0],PARAMETER["False_Northing",10000000.0],'
          'PARAMETER["Central_Meridian",-51.0],PARAMETER["Scale_Factor",0.9996],'
          'PARAMETER["Latitude_Of_Origin",0.0],UNIT["Meter",1.0]]')


def _paralelas(n=11, espac=5.0, comp=335.0, lon0=-48.3140, lat0=-19.0780, rumo=-129):
    """n linhas retas (2 vértices), afastadas `espac` m, como uma linha AB e suas paralelas."""
    k = 111320 * math.cos(math.radians(lat0))
    dx, dy = math.sin(math.radians(rumo)), math.cos(math.radians(rumo))
    nx, ny = dy, -dx
    out = []
    for i in range(n):
        x0, y0 = lon0 + nx * espac * i / k, lat0 + ny * espac * i / 110540
        out.append([(x0, y0), (x0 + dx * comp / k, y0 + dy * comp / 110540)])
    return out


def _gravar_shp(pasta, linhas, prj=WGS84_WKT, como_partes=False):
    os.makedirs(pasta, exist_ok=True)
    base = os.path.join(pasta, 'linhas')
    w = shapefile.Writer(base, shapeType=shapefile.POLYLINE)
    w.field('instance', 'N', 10, 0)
    if como_partes:
        w.line(linhas)
        w.record(0)
    else:
        for i, l in enumerate(linhas):
            w.line([l])
            w.record(i)
    w.close()
    open(base + '.prj', 'w').write(prj)
    return base + '.shp'


def _ler_saida(res):
    raiz = res['pasta']
    root = ET.parse(os.path.join(raiz, 'MasterData.xml')).getroot()
    curvas = root.findall('.//d:AdaptiveCurve', NS)
    geos = []
    for c in curvas:
        arq = c.find('d:Geometry/d:FilenameWithExtension', NS).text
        geos.append(json.load(open(os.path.join(raiz, 'SpatialFiles', arq))))
    return root, curvas, geos


def test_conjunto_unico_com_todas_as_linhas(tmp_path):
    res = lg.converter(_paralelas(), str(tmp_path), 'CLIENTE X', 'FAZENDA Y', 'TALHAO 1', min_comprimento=3)
    root, curvas, geos = _ler_saida(res)
    assert len(curvas) == 1 and curvas[0].get('Name') == 'TALHAO 1'
    segs = geos[0]['geometry']['coordinates']
    assert geos[0]['type'] == 'Feature' and geos[0]['geometry']['type'] == 'MultiLineString'
    assert len(segs) == 11
    assert all(len(p) == 4 and p[2:] == [0, 1] for s in segs for p in s)   # [lon, lat, 0, 1]
    # cliente / fazenda / talhão ligados pelos GUIDs
    cli, faz, tal = (root.find('.//d:%s' % t, NS) for t in ('Client', 'Farm', 'Field'))
    assert faz.get('Client') == cli.get('StringGuid')
    assert tal.find('d:Farm', NS).text == faz.get('StringGuid')
    assert curvas[0].get('TaggedEntity') == tal.get('StringGuid')


def test_uma_curva_por_linha_numerada_na_ordem_do_arquivo(tmp_path):
    res = lg.converter(_paralelas(), str(tmp_path), 'C', 'F', 'T', separadas=True, min_comprimento=3)
    _, curvas, geos = _ler_saida(res)
    assert [c.get('Name') for c in curvas] == ['LINHA %02d' % i for i in range(1, 12)]
    origem = _paralelas()
    for i in (0, 5, 10):          # LINHA 01 = 1a linha do arquivo
        p = geos[i]['geometry']['coordinates'][0][0]
        assert math.isclose(p[0], origem[i][0][0], abs_tol=1e-9)


def test_numeracao_segue_o_arquivo_mesmo_invertido(tmp_path):
    invertidas = list(reversed(_paralelas()))
    res = lg.converter(invertidas, str(tmp_path), 'C', 'F', 'T', separadas=True, min_comprimento=3)
    _, _, geos = _ler_saida(res)
    assert math.isclose(geos[0]['geometry']['coordinates'][0][0][0], invertidas[0][0][0], abs_tol=1e-9)


def test_linha_reta_recebe_vertices_a_cada_7m():
    l = _paralelas(n=1)[0]
    d = lg.densificar(l)
    passos = [lg.distancia_m(a, b) for a, b in zip(d, d[1:])]
    assert len(d) > 40 and max(passos) <= 7.0 + 1e-6


def test_descarta_trechos_curtos(tmp_path):
    linhas = _paralelas(n=3) + [[(-48.31, -19.07), (-48.31001, -19.07)]]   # ~1 m
    res = lg.converter(linhas, str(tmp_path), 'C', 'F', 'T', min_comprimento=20)
    assert res['descartadas'] == 1 and res['segmentos'] == 3


def test_serpentina_inverte_uma_sim_outra_nao(tmp_path):
    res = lg.converter(_paralelas(n=4), str(tmp_path), 'C', 'F', 'T', serpentina=True, min_comprimento=3)
    _, _, geos = _ler_saida(res)
    s = geos[0]['geometry']['coordinates']
    o = _paralelas(n=4)
    assert math.isclose(s[0][0][0], o[0][0][0], abs_tol=1e-9)
    assert math.isclose(s[1][0][0], o[1][1][0], abs_tol=1e-9)


def test_shapefile_multiparte_e_utm(tmp_path):
    pytest.importorskip('pyproj')
    from pyproj import Transformer
    tr = Transformer.from_crs(4326, 31982, always_xy=True)
    utm = [[tr.transform(x, y) for x, y in l] for l in _paralelas(n=5)]
    shp = _gravar_shp(str(tmp_path / 'in'), utm, prj=UTM22S, como_partes=True)
    linhas = lg.ler_shapefile(shp, fabrica_pyproj)
    assert len(linhas) == 5
    x, y = linhas[0][0]
    assert -50 < x < -46 and -21 < y < -18


def test_zip_tem_a_pasta_gen4_na_raiz(tmp_path):
    res = lg.converter(_paralelas(n=2), str(tmp_path), 'C', 'F', 'Talhão Ç/1', min_comprimento=3)
    nomes = zipfile.ZipFile(res['zip']).namelist()
    assert 'Gen4/MasterData.xml' in nomes
    assert any(n.startswith('Gen4/SpatialFiles/AdaptiveCurve') and n.endswith('.gjson') for n in nomes)
    xml = open(os.path.join(res['pasta'], 'MasterData.xml'), 'rb').read()
    assert xml.startswith(b'<?xml version="1.0" encoding="utf-8"?><SetupFile')   # sem BOM, numa linha
    assert b'\n' not in xml
    ET.fromstring(xml)                                                          # nome com acento/barra escapado
