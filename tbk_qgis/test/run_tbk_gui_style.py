# #####################################################################
# Run a TBk workflow headless the way the QGIS Processing dialog does (QgsProcessingAlgRunnerTask with a
# context from processing.tools.dataobjects), not via processing.run(). Prints the Processing log (UI)
# lines with the prefix "UI| ".
#
# Why: some behaviour differs between processing.run() and the dialog, e.g. QGIS calls
# prepareAlgorithm() itself, and the context can reach prepareAlgorithm() as a different Python wrapper
# than processAlgorithm() in QGIS Desktop (found 2026-11-26, TBk version header).
#
# Usage (from the repo root, test data in data/, output gitignored in data/tbk_test_output/):
#   cmd //c "C:\OSGeo4W\bin\python-qgis-ltr_with_processing_and_grass.bat" tbk_qgis\test\run_tbk_gui_style.py
#       [--regions] [--plugin-root <folder containing tbk_qgis>] [--out <output root>]
# --plugin-root: test e.g. the deployed copy (%APPDATA%/QGIS/QGIS3/profiles/default/python/plugins)
# instead of the working tree.
# 26.11.2026
# (C) Hannes Horneber, HAFL
# #####################################################################

import argparse
import pathlib
import sys

repo = pathlib.Path(__file__).resolve().parents[2].as_posix()
parser = argparse.ArgumentParser()
parser.add_argument('--alg', default='TBk:Generate BK', help='algorithm id')
parser.add_argument('--regions', action='store_true', help='test perimeter with 3 regions (fieldname_region)')
parser.add_argument('--plugin-root', default=repo, help='folder that contains tbk_qgis (default: this repo)')
parser.add_argument('--out', default=f'{repo}/data/tbk_test_output', help='output_root')
args = parser.parse_args()

sys.path.insert(0, args.plugin_root)
sys.path.append('C:/OSGeo4W/apps/qgis-ltr/python/plugins')  # processing, grassprovider
from qgis.core import QgsApplication, QgsProcessingFeedback, QgsProcessingAlgRunnerTask

QgsApplication.setPrefixPath('C:/OSGeo4W/apps/qgis-ltr', True)
qgs = QgsApplication([], False)
qgs.initQgis()
from processing.core.Processing import Processing
Processing.initialize()
from processing.tools import dataobjects
from grassprovider.grass_provider import GrassProvider
import tbk_qgis
from tbk_qgis.tbk_qgis_provider import TBkProvider

print('# tbk_qgis loaded from', tbk_qgis.__file__)
provider = TBkProvider()  # keep references, else garbage-collected
QgsApplication.processingRegistry().addProvider(provider)
grass_provider = GrassProvider()
QgsApplication.processingRegistry().addProvider(grass_provider)


class PrintFeedback(QgsProcessingFeedback):
    def pushInfo(self, info):
        print('UI| ' + info)

    def pushWarning(self, warning):
        print('UI| WARNING ' + warning)

    def reportError(self, error, fatalError=False):
        print('UI| ERROR ' + error)


params = {
    'vhm_10m': f'{repo}/data/tbk_2012/VHM_10m.tif',
    'vhm_150cm': f'{repo}/data/tbk_2012/VHM_150cm.tif',
    'coniferous_raster': f'{repo}/data/tbk_2012/MG_10m.tif',
    'coniferous_raster_for_classification': f'{repo}/data/tbk_2012/MG_10m_binary.tif',
    'perimeter': f'{repo}/data/basedata/waldmaske_hafl.gpkg|layername=waldmaske_hafl',
    'output_root': args.out,
    'config_file': '', 'vegZoneDefault': 2, 'vegZoneLayer': None, 'vegZoneLayerField': '',
    'forestSiteDefault': '', 'forestSiteLayer': None, 'forestSiteLayerField': '',
}
if args.regions:
    params.update(perimeter=f'{repo}/data/basedata/waldmaske_hafl_regions3_example.gpkg', fieldname_region='region')

alg = QgsApplication.processingRegistry().createAlgorithmById(args.alg)
if alg is None:
    sys.exit(f'Algorithm not found: {args.alg}')
# the dialog passes every parameter, so fill defaults (processing does not, see CLAUDE.md)
for definition in alg.parameterDefinitions():
    params.setdefault(definition.name(), definition.defaultValue())
params = {k: v for k, v in params.items() if alg.parameterDefinition(k) is not None}

feedback = PrintFeedback()
context = dataobjects.createContext(feedback)                       # as AlgorithmDialog does
task = QgsProcessingAlgRunnerTask(alg, params, context, feedback)   # calls prepare() -> prepareAlgorithm()
print('# task finished ok:', task.run())                            # run in this thread (dialog: background)
