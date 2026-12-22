# *************************************************************************** #
# Add new field NH(german abreviation (Nadelholz) for coniferous) for coniferous proportion.
#
# WARNING: identical coordinate system needed!
#
# Authors: Hannes Horneber, Dominique Weber, Christoph Schaller (BFH-HAFL)
# *************************************************************************** #
"""
/***************************************************************************
    TBk: Toolkit Bestandeskarte (QGIS Plugin)
    Toolkit for the generating and processing forest stand maps
    Copyright (C) 2025 BFH-HAFL (hannes.horneber@bfh.ch, christian.rosset@bfh.ch)

    This program is free software: you can redistribute it and/or modify
    it under the terms of the GNU Affero General Public License as published by
    the Free Software Foundation, either version 3 of the License, or
    (at your option) any later version.

    This program is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
    GNU Affero General Public License for more details.

    You should have received a copy of the GNU Affero General Public License
    along with this program.  If not, see <https://www.gnu.org/licenses/>.
 ***************************************************************************/
"""
import logging
import sys
import os
import shutil
from typing import Dict
from qgis import core
from PyQt5.QtWidgets import *
from PyQt5.QtCore import QVariant, QMetaType
from qgis.utils import iface
from qgis.core import QgsProject
import processing

from tbk_qgis.tbk.general.tbk_utilities import *

# Substep narration only (file/console at DEBUG); joins the "6 Add coniferous proportion"
# logger stream set up by tool_add_coniferous_proportion.py, the only caller of this function.
log = logging.getLogger('6 Add coniferous proportion')


def add_coniferous_proportion(working_root,
                              tmp_output_folder,
                              dg_layer,
                              stands_dg_copy,
                              coniferous_raster,
                              calc_main_layer,
                              tbk_result_dir,
                              del_tmp=True,
                              gdal_create_options='COMPRESS=DEFLATE|PREDICTOR=2|ZLEVEL=9',
                              context=None,
                              feedback=None):
    # feedback=None (e.g. Y_legacy callers) still gets the Start/step/Finished lines in the
    # log file via SubprocessTimer(log=log) - only the Processing feedback panel is skipped.
    timer = SubprocessTimer(feedback, "Add coniferous proportion", "A", log=log)

    timer.step("loading files...")
    if coniferous_raster == 'null' or coniferous_raster == None:
        timer.step("No coniferous raster found.")
        timer.finish()
        return stands_dg_copy

    timer.step("calc mean coniferous proportion...")

    # No shared `context` here (feedback alone still gives cancellation): this appends fields
    # directly to the real stands_dg_copy file, which is immediately re-opened below via a fresh
    # QgsVectorLayer - sharing context keeps this write on a cached, uncommitted connection,
    # so the fresh re-open doesn't see the new nh_mean field (it reads back as NULL).
    zonal_statistics(coniferous_raster, stands_dg_copy, 'nh_', [2], feedback=feedback)

    stands_layer_copy = QgsVectorLayer(stands_dg_copy, "stands", "ogr")

    with edit(stands_layer_copy):
        # Add NH fields
        provider = stands_layer_copy.dataProvider()
        provider.addAttributes([QgsField("NH", QMetaType.Int)])
        stands_layer_copy.updateFields()

        # Write NH attribute per stand
        for i, f in enumerate(stands_layer_copy.getFeatures()):
            if i % 2000 == 0 and feedback is not None and feedback.isCanceled():
                break
            f["NH"] = f["nh_mean"]
            stands_layer_copy.updateFeature(f)

    if feedback is not None and feedback.isCanceled():
        timer.finish()
        return stands_dg_copy

    # NH OS
    if calc_main_layer:
        timer.step("calc mean coniferous proportion for main layer...")
        # dg raster layer
        # todo: variable name refers to the upper layer(os) file but the main layer file is used since at least 2023. Not sure if wanted
        dg_layer_os = dg_layer

        # minimum degree of cover to select valid 10 m NH pixels
        cover = 40
        # output raster file
        tmp_files_names = {
            "dg_layer_os_nh": "nh_os.tif",
            "dg_layer_os_1m": "dg_layer_os_1m.tif",
            "dg_layer_os_10m_sum": "dg_layer_os_10m_sum.tif",
            "dg_layer_os_10m_mask": "dg_layer_os_10m_mask.tif",
        }

        # Dictionary containing the path to temp files
        tmp_files = {key: os.path.join(tmp_output_folder, filename) for key, filename in tmp_files_names.items()}

        # Resample os layer to 1m to align with 10m raster
        # No shared `context` from here down to the delete_raster() calls below (feedback alone
        # still gives cancellation): these read/write real named temp files that get deleted by
        # hand when del_tmp is set, and resolving them through our long-lived workflow context
        # leaves the file locked open under Windows until the whole run's context is torn down -
        # the explicit cleanup then fails with "Permission denied" (verified in isolation: same
        # context -> same lock regardless of is_child_algorithm; no shared context -> no lock).
        param = {'INPUT': dg_layer_os, 'SOURCE_CRS': None, 'TARGET_CRS': None, 'RESAMPLING': 1, 'NODATA': None,
                 'TARGET_RESOLUTION': 1, 'OPTIONS': gdal_create_options, 'DATA_TYPE': 0,
                 'TARGET_EXTENT': None, 'TARGET_EXTENT_CRS': None, 'MULTITHREADING': False, 'EXTRA': '',
                 'OUTPUT': tmp_files["dg_layer_os_1m"]}
        algoOutput = processing.run("gdal:warpreproject", param, feedback=feedback)

        # Aggregate os sum per 10m Sentinel-2 pixel
        meta_data = get_raster_metadata(coniferous_raster)
        extent = "{0},{1},{2},{3} [EPSG:{4}]".format(meta_data["extent"][0],
                                                     meta_data["extent"][2],
                                                     meta_data["extent"][1],
                                                     meta_data["extent"][3],
                                                     meta_data["epsg"])

        param = {'input': tmp_files["dg_layer_os_1m"], 'method': 8, 'quantile': 0.5, '-n': False, '-w': False,
                 'output': tmp_files["dg_layer_os_10m_sum"],
                 'GRASS_REGION_PARAMETER': extent, 'GRASS_REGION_CELLSIZE_PARAMETER': 10, 'GRASS_RASTER_FORMAT_OPT': '',
                 'GRASS_RASTER_FORMAT_META': ''}
        algoOutput = run_grass_algorithm("r.resamp.stats", param, feedback=feedback)

        meta_data = get_raster_metadata(dg_layer_os)
        param = {'INPUT': tmp_files["dg_layer_os_10m_sum"],
                 'CRS': QgsCoordinateReferenceSystem('EPSG:{0}'.format(meta_data["epsg"]))}
        processing.run("gdal:assignprojection", param, feedback=feedback)

        # Reclassify
        condition_string = "(A > {0})*1".format(str(cover))
        param = {'INPUT_A': tmp_files["dg_layer_os_10m_sum"], 'BAND_A': 1,
                 'INPUT_B': None, 'BAND_B': -1,
                 'INPUT_C': None, 'BAND_C': -1,
                 'INPUT_D': None, 'BAND_D': -1,
                 'INPUT_E': None, 'BAND_E': -1,
                 'INPUT_F': None, 'BAND_F': -1,
                 'FORMULA': condition_string, 'NO_DATA': None, 'RTYPE': 0,
                 'OPTIONS': gdal_create_options, 'EXTRA': '',
                 'OUTPUT': tmp_files["dg_layer_os_10m_mask"]}
        processing.run("gdal:rastercalculator", param, feedback=feedback)

        # Extract pixels covered by OS
        formula = "A*B"
        param = {'INPUT_A': coniferous_raster, 'BAND_A': 1,
                 'INPUT_B': tmp_files["dg_layer_os_10m_mask"], 'BAND_B': 1,
                 'INPUT_C': None, 'BAND_C': -1,
                 'INPUT_D': None, 'BAND_D': -1,
                 'INPUT_E': None, 'BAND_E': -1,
                 'INPUT_F': None, 'BAND_F': -1,
                 'FORMULA': formula, 'NO_DATA': None, 'RTYPE': 0,
                 'OPTIONS': gdal_create_options, 'EXTRA': '',
                 'OUTPUT': tmp_files["dg_layer_os_nh"]}
        processing.run("gdal:rastercalculator", param, feedback=feedback)

        # Calculate mean NH_OS
        zonal_statistics(tmp_files["dg_layer_os_nh"], stands_dg_copy, 'nh_os_', [2], feedback=feedback)

        # Calculate sum NH_OS pixels
        zonal_statistics(tmp_files["dg_layer_os_10m_mask"], stands_dg_copy, 'nhm_', [1], feedback=feedback)

        with edit(stands_layer_copy):
            # Add NH fields
            provider = stands_layer_copy.dataProvider()
            provider.addAttributes([QgsField("NH_OS", QMetaType.Int),
                                    QgsField("NH_OS_PIX", QMetaType.Int)])
            stands_layer_copy.updateFields()

            # Write NH_OS attribute per stand
            for i, f in enumerate(stands_layer_copy.getFeatures()):
                if i % 2000 == 0 and feedback is not None and feedback.isCanceled():
                    break
                # todo: It looks like NH_OS_PIX field is not necessary. we could do:
                #  if f["NH_OS_PIX"] > 0:
                #  f["NH_OS"] = f["nh_os_mean"]...
                f["NH_OS_PIX"] = f["nhm_sum"]
                if f["NH_OS_PIX"] > 0:
                    f["NH_OS"] = f["nh_os_mean"]
                else:
                    # set value to -1 if no NH_OS pixels
                    f["NH_OS"] = -1
                stands_layer_copy.updateFeature(f)

        # Delete tmp files and fields
        if del_tmp:
            delete_fields(stands_layer_copy, ['nh_count', "nh_mean", 'nh_sum',
                                              'nhm_count', 'nhm_mean', "nhm_sum",
                                              'nh_os_count', "nh_os_mean", 'nh_os_sum',
                                              'NH_OS_PIX'])

            delete_raster(tmp_files["dg_layer_os_1m"])
            delete_raster(tmp_files["dg_layer_os_10m_sum"])
            delete_raster(tmp_files["dg_layer_os_nh"])
            delete_raster(tmp_files["dg_layer_os_10m_mask"])

    timer.finish()
    return stands_dg_copy


def zonal_statistics(input_raster: str, input_vector: str, column_prefix: str, stats: list, rasterband=1,
                     context=None, feedback=None) -> Dict:
    """
    For the statistics: 0=count, 1=sum, 2=mean
    """
    return processing.run("qgis:zonalstatistics", {
        'INPUT_RASTER': input_raster,
        'RASTER_BAND': rasterband,
        'INPUT_VECTOR': input_vector,
        'COLUMN_PREFIX': column_prefix,
        'STATISTICS': stats}, context=context, feedback=feedback, is_child_algorithm=True)
