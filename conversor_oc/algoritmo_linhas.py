# -*- coding: utf-8 -*-
import os

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingOutputFile,
    QgsProcessingOutputFolder,
    QgsProcessingOutputNumber,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterString,
    QgsProject,
    QgsWkbTypes,
)
from qgis.PyQt.QtGui import QIcon

from .core import linhas_gen4


class LinhasGen4Algorithm(QgsProcessingAlgorithm):
    ENTRADA = 'ENTRADA'
    CLIENTE = 'CLIENTE'
    FAZENDA = 'FAZENDA'
    TALHAO = 'TALHAO'
    NOME = 'NOME'
    SEPARADAS = 'SEPARADAS'
    SERPENTINA = 'SERPENTINA'
    MIN_COMP = 'MIN_COMPRIMENTO'
    SAIDA = 'SAIDA'
    ZIP = 'ZIP'
    PASTA = 'PASTA_GEN4'
    TOTAL = 'LINHAS'

    def name(self):
        return 'linhas_gen4'

    def displayName(self):  # noqa: N802
        return 'Linhas para monitor Geração 4 / G5'

    def group(self):
        return ''

    def groupId(self):  # noqa: N802
        return ''

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), 'icon_linhas.png'))

    def shortHelpString(self):  # noqa: N802
        return (
            '<p>Transforma uma camada de <b>linhas</b> (linhas de plantio, curvas de nível, linhas AB '
            'desenhadas no QGIS…) em uma <b>curva adaptativa</b> para monitores John Deere '
            '<b>Geração 4</b> e <b>G5</b>, no mesmo formato que o monitor exporta pelo File Manager.</p>'
            '<p>Por padrão, todas as linhas viram <b>um conjunto único de passadas</b> (cada linha é '
            'um segmento da curva, como se tivesse sido gravada dirigindo). Com a opção '
            '<i>uma curva por linha</i>, cada linha vira uma trilha separada.</p>'
            '<p>As linhas são numeradas de um lado ao outro do talhão, no mesmo sentido do arquivo; '
            'linhas retas com só 2 vértices recebem pontos a cada ~7 m; trechos menores que o '
            'comprimento mínimo são descartados. Qualquer sistema de coordenadas é reprojetado '
            'para WGS84.</p>'
            '<p><b>Como levar ao monitor:</b> copie a pasta <b>Gen4</b> gerada (dentro da pasta com o '
            'nome do talhão) para a <b>raiz</b> do pen drive e, no monitor, use '
            '<i>Menu &gt; Sistema &gt; File Manager &gt; Importar do USB</i>. Curvas adaptativas não '
            'são levadas pelo Data Sync do Operations Center: a transferência é por arquivo.</p>'
        )

    def createInstance(self):  # noqa: N802
        return LinhasGen4Algorithm()

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.ENTRADA, 'Camada de linhas', [QgsProcessing.TypeVectorLine]))
        self.addParameter(QgsProcessingParameterString(self.CLIENTE, 'Cliente'))
        self.addParameter(QgsProcessingParameterString(self.FAZENDA, 'Fazenda'))
        self.addParameter(QgsProcessingParameterString(self.TALHAO, 'Talhão'))
        self.addParameter(QgsProcessingParameterString(
            self.NOME, 'Nome do conjunto no monitor (vazio = nome do talhão)', optional=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.SEPARADAS, 'Uma curva por linha (em vez de um conjunto único)', defaultValue=False))
        self.addParameter(QgsProcessingParameterBoolean(
            self.SERPENTINA, 'Alternar o sentido das linhas (vai e volta)', defaultValue=False))
        self.addParameter(QgsProcessingParameterNumber(
            self.MIN_COMP, 'Descartar linhas menores que (m)',
            type=QgsProcessingParameterNumber.Double, defaultValue=20.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterFolderDestination(self.SAIDA, 'Pasta de saída'))
        self.addOutput(QgsProcessingOutputFolder(self.PASTA, 'Pasta Gen4 (copiar para o pen drive)'))
        self.addOutput(QgsProcessingOutputFile(self.ZIP, 'Zip com a pasta Gen4'))
        self.addOutput(QgsProcessingOutputNumber(self.TOTAL, 'Linhas gravadas'))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        fonte = self.parameterAsSource(parameters, self.ENTRADA, context)
        if fonte is None:
            raise QgsProcessingException('Camada de linhas inválida.')
        cliente = self.parameterAsString(parameters, self.CLIENTE, context).strip()
        fazenda = self.parameterAsString(parameters, self.FAZENDA, context).strip()
        talhao = self.parameterAsString(parameters, self.TALHAO, context).strip()
        if not (cliente and fazenda and talhao):
            raise QgsProcessingException('Preencha cliente, fazenda e talhão.')
        nome = (self.parameterAsString(parameters, self.NOME, context) or '').strip() or None
        saida = self.parameterAsString(parameters, self.SAIDA, context)

        ct = QgsCoordinateTransform(fonte.sourceCrs(), QgsCoordinateReferenceSystem('EPSG:4326'),
                                    QgsProject.instance())
        linhas = []
        total = fonte.featureCount() or 1
        for n, feat in enumerate(fonte.getFeatures()):
            if feedback.isCanceled():
                break
            geom = feat.geometry()
            if geom.isNull() or geom.type() != QgsWkbTypes.LineGeometry:
                continue
            geom.transform(ct)
            partes = geom.asMultiPolyline() if geom.isMultipart() else [geom.asPolyline()]
            for parte in partes:
                linhas.append([(p.x(), p.y()) for p in parte])
            feedback.setProgress(80.0 * n / total)
        if not linhas:
            raise QgsProcessingException('A camada não tem linhas.')

        try:
            res = linhas_gen4.converter(
                linhas, saida, cliente, fazenda, talhao, nome,
                separadas=self.parameterAsBool(parameters, self.SEPARADAS, context),
                serpentina=self.parameterAsBool(parameters, self.SERPENTINA, context),
                min_comprimento=self.parameterAsDouble(parameters, self.MIN_COMP, context))
        except ValueError as e:
            raise QgsProcessingException(str(e))
        feedback.setProgress(100)
        feedback.pushInfo('%d linhas gravadas em %d curva(s); %d trechos curtos descartados.'
                          % (res['segmentos'], res['curvas'], res['descartadas']))
        feedback.pushInfo('Copie esta pasta para a raiz do pen drive: %s' % res['pasta'])
        return {self.SAIDA: saida, self.PASTA: res['pasta'], self.ZIP: res['zip'],
                self.TOTAL: res['segmentos']}
