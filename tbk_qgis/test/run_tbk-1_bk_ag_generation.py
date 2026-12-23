# -*- coding: utf-8 -*-
"""External call to QGIS to run/test/debug the TBk plugin BK AG algorithm

This script runs the BK AG algorithm in a QGIS application without UI.

Make sure to run this with a Python environment similar (or identical) to the QGIS Python.
The environment needs to know about QGIS, the QGIS Core Plugins (i.e. Processing, GRASS) and the TBk Plugin.
Set your PYTHONPATH accordingly or use sys.path.append to add paths to these modules as needed.

Run it with C:/OSGeo4W/bin/python-qgis-ltr_with_processing_and_grass.bat (sets the GRASS environment).
"""

__author__ = 'Berner Fachhochschule HAFL'
__date__ = '2023-10-18'
__copyright__ = '(C) 2023 by Berner Fachhochschule HAFL'

import sys
from qgis.core import (
    QgsApplication,
    Qgis
)
import pathlib

# Path to the TBk plugin folder/repository, containing plugin code and test data
tbk_path = pathlib.Path(__file__).resolve().parents[2].as_posix()

# The path to the plugin is environment specific
# Appending it is only necessary if that path is not on the PYTHONPATH. Do so e.g. with:
sys.path.append(tbk_path)
from tbk_qgis.tbk_qgis_provider import TBkProvider


print("\n\n#==============================#")
print("####   TEST TBK ALGORITHM   ####")
print("####------------------------####")
print("# imported TBk Provider")
print("# init QGIS Application")

# initialize QGIS Application
# See https://gis.stackexchange.com/a/155852/4972 for details about the prefix
QgsApplication.setPrefixPath('C:/OSGeo4W/apps/qgis-ltr', True)
qgs = QgsApplication([], False)
qgs.initQgis()

print("# load & init Processing")
# The path to the QGIS processing plugin (core) is environment specific
# Appending it is only necessary if that path is not on the PYTHONPATH. Do so e.g. with:
sys.path.append('C:/OSGeo4W/apps/qgis-ltr/python/plugins')
import processing
from processing.core.Processing import Processing
Processing.initialize()

# Add TBk Plugin Provider so that the QGIS instance knows about it's algorithms
# (keep a reference to the providers, otherwise they are garbage collected)
provider = TBkProvider()
QgsApplication.processingRegistry().addProvider(provider)

# Add GRASS Provider (a separate plugin, not part of Processing.initialize())
from grassprovider.grass_provider import GrassProvider
grass_provider = GrassProvider()
QgsApplication.processingRegistry().addProvider(grass_provider)

# Get versions of tools
print("####------------------------####")
from grassprovider.grass_utils import GrassUtils
from processing.algs.gdal.GdalUtils import GdalUtils
print(f"# QGIS Version: {Qgis.QGIS_VERSION}")
print(f"# Python Version: {sys.version}")
print(f"# GRASS Version: {GrassUtils.installedVersion()}")
print(f"# GDAL Version: {GdalUtils.version()}")
print("#==============================#\n")
print("####  call TBk Algorithm    ####")
print("#------------------------------#\n\n")

# Main call of the algorithm
params = {
    'VHM': f'{tbk_path}/data/basedata/vhm_ALS-FINTCH2021_HAFL_2012.tif',
    'perimeter': f'{tbk_path}/data/basedata/waldmaske_hafl_regions3_example.gpkg',
    'field_dissolve': 'region',
    'roads': None,  # with roads (96 parts):
    # 'roads': f'{tbk_path}/data/basedata/base_data_preprocessed/swissTLM3D_TLM_STRASSE_HAFL_2023.gpkg',
    'output_root': f'{tbk_path}/data/tbk_test_output'}

# processing.run() doesn't fill in defaults for parameters missing from the dict
alg = QgsApplication.processingRegistry().createAlgorithmById("TBk:1b Delineate Stands (BK AG)")
for definition in alg.parameterDefinitions():
    params.setdefault(definition.name(), definition.defaultValue())

processing.run("TBk:1b Delineate Stands (BK AG)", params)
