# -*- coding: utf-8 -*-
import os

from qgis.core import QgsApplication
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .provider import ConversorOCProvider

MENU = 'Conversor Operations Center'
FERRAMENTAS = [
    ('icon.png', 'Converter mapas para o Operations Center…', 'conversoroc:converter_mapas'),
    ('icon_linhas.png', 'Linhas para monitor Geração 4 / G5…', 'conversoroc:linhas_gen4'),
]


class ConversorOCPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.actions = []

    def initProcessing(self):  # noqa: N802
        self.provider = ConversorOCProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):  # noqa: N802
        self.initProcessing()
        pasta = os.path.dirname(__file__)
        for icone, texto, alg in FERRAMENTAS:
            action = QAction(QIcon(os.path.join(pasta, icone)), texto, self.iface.mainWindow())
            action.triggered.connect(lambda _=False, a=alg: self.abrir(a))
            self.iface.addToolBarIcon(action)
            self.iface.addPluginToMenu(MENU, action)
            self.actions.append(action)

    def unload(self):
        if self.provider:
            QgsApplication.processingRegistry().removeProvider(self.provider)
        for action in self.actions:
            self.iface.removePluginMenu(MENU, action)
            self.iface.removeToolBarIcon(action)
        self.actions = []

    def abrir(self, algoritmo):
        import processing
        processing.execAlgorithmDialog(algoritmo)
