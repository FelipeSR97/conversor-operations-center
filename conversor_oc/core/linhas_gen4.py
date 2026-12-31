# -*- coding: utf-8 -*-
"""
Linhas (polilinhas) -> curva adaptativa para monitores John Deere Geração 4 / G5.

Formato do File Manager do monitor (Exportar/Importar via USB), validado no Geração 4:

    Gen4/
    ├── MasterData.xml                  SetupFile (esquema 2.19): cliente, fazenda, talhão, trilhas
    └── SpatialFiles/
        └── AdaptiveCurve<guid>.gjson   GeoJSON Feature / MultiLineString, vértices [lon, lat, 0, 1]

Cada linha vira um SEGMENTO de uma única curva adaptativa: o monitor mostra um conjunto de
passadas, como se tivessem sido gravadas dirigindo. Opcionalmente, uma curva por linha.

Não depende do QGIS: a reprojeção é uma função injetada (QGIS no plugin, pyproj nos testes).
"""
import datetime
import json
import math
import os
import re
import shutil
import uuid
import zipfile
from xml.sax.saxutils import quoteattr

try:
    from .ext import shapefile
except ImportError:  # execução fora do pacote
    from ext import shapefile

CABECALHO = ('<?xml version="1.0" encoding="utf-8"?><SetupFile '
             'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
             'xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns="urn:schemas-johndeere-com:Setup">'
             '<SourceApp minor="0" major="0" build="0" revision="0" nameSourceApp="" SourceAppClientId="" />'
             '<FileSchemaVersion nonProductionCode="0"><FileSchemaContentVersion major="2" minor="19" />'
             '<UnitOfMeasureVersion major="1" minor="8" /><RepresentationSystemVersion major="3" minor="13" />'
             '</FileSchemaVersion>')
PASSO_VERTICES = 7.0      # o monitor grava um vértice a cada ~7 m


def distancia_m(a, b):
    """Distância aproximada em metros entre dois pontos (lon, lat)."""
    lat = math.radians((a[1] + b[1]) / 2)
    return math.hypot((a[0] - b[0]) * 111320 * math.cos(lat), (a[1] - b[1]) * 110540)


def comprimento_m(pts):
    return sum(distancia_m(p, q) for p, q in zip(pts, pts[1:]))


def densificar(pts, passo=PASSO_VERTICES):
    """Subdivide trechos maiores que `passo` (linhas AB vêm só com 2 vértices)."""
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = int(distancia_m(a, b) // passo)
        for i in range(1, n + 1):
            t = i / (n + 1)
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        out.append(b)
    return out


def preparar(linhas, min_comprimento=20.0):
    """Limpa e filtra as linhas (já em lon/lat). Retorna (linhas, nº descartadas)."""
    boas, descartadas = [], 0
    for pts in linhas:
        pts = [(float(x), float(y)) for x, y in pts]
        pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
        if len(pts) < 2 or comprimento_m(pts) < min_comprimento:
            descartadas += 1
            continue
        boas.append(densificar(pts))
    return boas, descartadas


def ordenar(linhas):
    """Numera de um lado ao outro do talhão (perpendicular ao rumo médio),
    no mesmo sentido da ordem original: a 1a linha do arquivo fica com o número 1."""
    if len(linhas) < 2:
        return list(linhas)
    cs = ss = 0.0
    for l in linhas:
        t = math.atan2(l[-1][1] - l[0][1], l[-1][0] - l[0][0])
        cs, ss = cs + math.cos(2 * t), ss + math.sin(2 * t)
    rumo = math.atan2(ss, cs) / 2
    nx, ny = -math.sin(rumo), math.cos(rumo)
    k = math.cos(math.radians(linhas[0][0][1]))

    def offset(l):
        c = l[len(l) // 2]
        return c[0] * k * nx + c[1] * ny
    idx = sorted(range(len(linhas)), key=lambda i: offset(linhas[i]))
    if idx[0] > idx[-1]:
        idx.reverse()
    return [linhas[i] for i in idx]


def _nome_arquivo(s):
    return re.sub(r'_+', '_', re.sub(r'[^A-Za-z0-9_-]+', '_', s)).strip('_')[:60] or 'linhas'


def gerar_gen4(linhas, saida, cliente, fazenda, talhao, nome=None, separadas=False,
               serpentina=False, prefixo='LINHA'):
    """
    Grava <saida>/<talhao>/Gen4/... e <saida>/<talhao>_Gen4.zip.
    `linhas`: listas de (lon, lat) já preparadas e ordenadas.
    Retorna dict(pasta=..., zip=..., curvas=n, segmentos=n).
    """
    if not linhas:
        raise ValueError('nenhuma linha válida para gravar')
    if serpentina:
        linhas = [l if i % 2 == 0 else l[::-1] for i, l in enumerate(linhas)]
    grupos = [[l] for l in linhas] if separadas else [linhas]

    base = os.path.join(saida, _nome_arquivo(talhao))
    if os.path.exists(base):
        shutil.rmtree(base)
    raiz = os.path.join(base, 'Gen4')
    os.makedirs(os.path.join(raiz, 'SpatialFiles'))
    data_local = datetime.datetime.now().astimezone().isoformat(timespec='microseconds')
    data_utc = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    g_cli, g_faz, g_tal = (str(uuid.uuid4()) for _ in range(3))
    casas = len(str(len(grupos)))
    trilhas = []
    for i, grupo in enumerate(grupos, 1):
        g = str(uuid.uuid4())
        arq = 'AdaptiveCurve%s.gjson' % g
        geo = {'geometry': {'coordinates': [[[x, y, 0, 1] for x, y in seg] for seg in grupo],
                            'type': 'MultiLineString'}, 'type': 'Feature'}
        with open(os.path.join(raiz, 'SpatialFiles', arq), 'w', encoding='utf-8', newline='') as f:
            f.write(json.dumps(geo, separators=(',', ':')))
        nome_trilha = ('%s %0*d' % (prefixo, casas, i)) if separadas else (nome or talhao)
        p0 = grupo[0][0]
        trilhas.append(
            '<AdaptiveCurve Archived="false" StringGuid="%s" Name=%s TaggedEntity="%s">'
            '<SignalType Representation="dtSignalType" Value="dtiSignalTypeUnknown" />'
            '<Geometry><FilenameWithExtension>%s</FilenameWithExtension><Path>./SpatialFiles/</Path></Geometry>'
            '<SpatialProjection><ProjectionType Representation="dtProjectionType" Value="dtiProjectionDeere" />'
            '<ElevationReferencePoint Representation="vrElevation" Value="0" SourceUnit="m" /></SpatialProjection>'
            '<ReferenceLatitude Representation="vrLatitude" Value="%r" SourceUnit="arcdeg" />'
            '<ReferenceLongitude Representation="vrLongitude" Value="%r" SourceUnit="arcdeg" />'
            '</AdaptiveCurve>' % (g, quoteattr(nome_trilha), g_tal, arq, p0[1], p0[0]))
    xml = (CABECALHO + '<Setup>'
           '<Client Archived="false" StringGuid="%s" Name=%s />'
           '<Farm LastModifiedDate="%s" Archived="false" StringGuid="%s" Name=%s Client="%s" />'
           '<Field LastModifiedDate="%s" Archived="false" StringGuid="%s" Name=%s><Farm>%s</Farm></Field>'
           % (g_cli, quoteattr(cliente), data_local, g_faz, quoteattr(fazenda), g_cli,
              data_local, g_tal, quoteattr(talhao), g_faz)
           + '<Guidance><Tracks>' + ''.join(trilhas) + '</Tracks></Guidance>'
           '<SourceInformation><DisplayName /><Version /><SourceApplication /></SourceInformation>'
           '<CreatedDateTime>%s</CreatedDateTime></Setup></SetupFile>' % data_utc)
    with open(os.path.join(raiz, 'MasterData.xml'), 'w', encoding='utf-8', newline='') as f:
        f.write(xml)
    zpath = base + '_Gen4.zip'
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        for d, _, fs in os.walk(raiz):
            for f in sorted(fs):
                p = os.path.join(d, f)
                z.write(p, os.path.relpath(p, base).replace(os.sep, '/'))
    return dict(pasta=raiz, zip=zpath, curvas=len(grupos), segmentos=len(linhas))


def ler_shapefile(caminho, fabrica_transformador=None):
    """Linhas de um shapefile (POLYLINE/Z/M), cada parte separada, em lon/lat."""
    r = shapefile.Reader(caminho)
    prj = ''
    for ext in ('.prj', '.PRJ'):
        if os.path.exists(caminho[:-4] + ext):
            prj = open(caminho[:-4] + ext, encoding='latin1').read()
    bbox = r.bbox if len(r) else [0, 0, 0, 0]
    tr = None
    if abs(bbox[0]) > 180 or abs(bbox[1]) > 90:
        tr = fabrica_transformador(prj, bbox) if fabrica_transformador else None
        if tr is None:
            raise ValueError('coordenadas projetadas e não foi possível reprojetar (.prj ausente?)')
    linhas = []
    for s in r.shapes():
        if s.shapeType not in (shapefile.POLYLINE, shapefile.POLYLINEZ, shapefile.POLYLINEM):
            continue
        partes = list(s.parts) + [len(s.points)]
        for a, b in zip(partes, partes[1:]):
            pts = s.points[a:b]
            linhas.append([tr(x, y) for x, y in pts] if tr else [(x, y) for x, y in pts])
    return linhas


def converter(linhas_lonlat, saida, cliente, fazenda, talhao, nome=None, separadas=False,
              serpentina=False, min_comprimento=20.0):
    """Pipeline completo: prepara, ordena e grava. Retorna o dict de gerar_gen4 + descartadas."""
    linhas, desc = preparar(linhas_lonlat, min_comprimento)
    res = gerar_gen4(ordenar(linhas), saida, cliente, fazenda, talhao, nome, separadas, serpentina)
    res['descartadas'] = desc
    return res


if __name__ == '__main__':
    import argparse
    try:
        from .conversor import fabrica_pyproj
    except ImportError:
        from conversor import fabrica_pyproj
    ap = argparse.ArgumentParser(description='Linhas (shapefile) -> curva adaptativa Geração 4 / G5')
    ap.add_argument('shapefile')
    ap.add_argument('saida')
    ap.add_argument('--cliente', required=True)
    ap.add_argument('--fazenda', required=True)
    ap.add_argument('--talhao', required=True)
    ap.add_argument('--nome', help='nome do conjunto (padrão: o nome do talhão)')
    ap.add_argument('--separadas', action='store_true', help='uma curva por linha')
    ap.add_argument('--serpentina', action='store_true', help='alterna o sentido das linhas')
    ap.add_argument('--min-comprimento', type=float, default=20.0)
    a = ap.parse_args()
    r = converter(ler_shapefile(a.shapefile, fabrica_pyproj), a.saida, a.cliente, a.fazenda,
                  a.talhao, a.nome, a.separadas, a.serpentina, a.min_comprimento)
    print('%(segmentos)d linhas em %(curvas)d curva(s), %(descartadas)d descartadas -> %(zip)s' % r)
