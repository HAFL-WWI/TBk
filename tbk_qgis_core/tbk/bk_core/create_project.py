# *************************************************************************** #
# Copy QGIS project template for TBk output and adjust.
# Should run in a standalone process: Since QGIS opens the project to be created,
# if run in processing, it will close the currently loaded project to do so.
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

import sys
import logging
from pathlib import Path

if __name__ == "__main__":  # this will be invoked if this module is being run directly, but not via import!
    sys.path.insert(0, str(
        Path(__file__).parents[2]))  # add tbk directory to python path (so tbk.utility is found on path)
    # this import will work if above line is executed
    from tbk.utility.tbk_utilities import *
else:
    # this replaces above import, if this is executed in the regular QGIS environment where processing plugins are "known"
    from tbk_qgis_core.tbk.utility.tbk_utilities import *

from qgis.core import *
from qgis.gui import *

from shutil import copyfile


log = logging.getLogger('Create Project')


def create_project(working_root, tmp_output_folder, tbk_result_dir, tbk_tool_path, vhm_10m, vhm_150cm, coniferous_raster,
                   del_tmp):
    """
    Copies the project template and adjusts it. Runs inside the QGIS process (Generate BK calls it
    directly) on its own QgsProject object, so the project open in QGIS stays untouched. It used to
    run as a separate "python3" process, which on macOS found the system Python without QGIS, so
    TBk_Project.qgz was missing without an error (in-process approach as in dev/modularized e240ed2).
    """
    log.info("--------------------------------------------")
    log.info("START Create Project...")

    if not os.path.isdir(tbk_result_dir):
        os.makedirs(tbk_result_dir)

    # copy default Project file
    log.info("Copy Project...")
    project_copy_path = copy_resource_file(tbk_tool_path, os.path.join("resources", "TBk_Template.qgz"),
                                           tbk_result_dir, "TBk_Project.qgz")
    #    copy_resource_file(tbk_tool_path, os.path.join("resources", "BFH_Logo_A_de_100_RGB.png"),
    #                       tbk_result_dir, "BFH_Logo_A_de_100_RGB.png")
    #    copy_resource_file(tbk_tool_path, os.path.join("resources", "NorthArrow_04.svg"),
    #                       tbk_result_dir,"NorthArrow_04.svg")

    # set correct extent and spatial reference
    log.info("QGIS Project: Get Raster metadata for EPSG...")
    # vhm_10m_path = os.path.join(root_dir,vhm_10m)
    vhm_10m_path = vhm_10m
    meta_data = get_raster_metadata(vhm_10m_path)

    log.info("QGIS Project: Read project...")
    project = QgsProject()  # own project object, not QgsProject.instance() (the project open in QGIS)
    # Read without loading the layers' data: the template has web layers (COG/WMS) that can hang QGIS
    # < 3.44.15, and reading with all layers in the processing process crashed once right after a run
    # (2026-12-04). CRS, layouts and the layer XML are written back unchanged otherwise.
    if hasattr(Qgis, 'ProjectReadFlag'):  # QGIS >= 3.26
        dont_resolve_layers = Qgis.ProjectReadFlag.DontResolveLayers
    else:
        dont_resolve_layers = QgsProject.FlagDontResolveLayers
    project.read(project_copy_path, dont_resolve_layers)

    log.info("QGIS Project: Set spatial reference...")
    crs = QgsCoordinateReferenceSystem()
    crs.createFromString("EPSG:{0}".format(meta_data["epsg"]))

    project.setCrs(crs)

    for lyr in project.mapLayers().values():
        lyr.setCrs(crs)

    # (a QgsMapCanvas extent was set here; the canvas was not connected to the project, so it had no
    # effect, and a GUI widget must not be created in the processing thread)

    log.info("QGIS Project: Replace VHM paths...")
    # Replace VHM paths
    # layer = QgsProject.instance().mapLayersByName("Vegetationshöhe (VHM) 150cm")[0]
    # base_name = layer.name()
    # provider = layer.providerType()
    # options = layer.dataProvider().ProviderOptions()
    # layer.setDataSource(
    #     vhm_150cm,
    #     base_name,
    #     provider,
    #     options
    # )
    #
    # layer = QgsProject.instance().mapLayersByName("Vegetationshöhe (VHM) 10m")[0]
    # base_name = layer.name()
    # provider = layer.providerType()
    # options = layer.dataProvider().ProviderOptions()
    # layer.setDataSource(
    #     vhm_10m,
    #     base_name,
    #     provider,
    #     options
    # )
    #
    # layer = QgsProject.instance().mapLayersByName("Nadelholzanteil (WMG) 10m")[0]
    # base_name = layer.name()
    # provider = layer.providerType()
    # options = layer.dataProvider().ProviderOptions()
    # layer.setDataSource(
    #     coniferous_raster,
    #     base_name,
    #     provider,
    #     options
    # )

    log.info("QGIS Project: Update Layout extents...")

    def setLayoutExtent(name, bb):
        # get the project's layout
        plm = project.layoutManager()
        layout = plm.layoutByName(name)  # your layout name

        # get reference map
        refmap = layout.referenceMap()

        # set extent    
        refmap.zoomToExtent(bb)

    xmin = meta_data["extent"][0]
    ymin = meta_data["extent"][1]
    xmax = meta_data["extent"][2]
    ymax = meta_data["extent"][3]

    bb = QgsRectangle(xmin, ymin, xmax, ymax)

    setLayoutExtent("TBk_Bestandeskarte A1 Hochformat", bb)
    setLayoutExtent("TBk_Bestandeskarte A1 Querformat", bb)
    setLayoutExtent("TBk_Bestandeskarte A3 Hochformat", bb)
    setLayoutExtent("TBk_Bestandeskarte A3 Querformat", bb)

    log.info("QGIS Project: Write project.")
    project.write()


def copy_resource_file(tbk_tool_path, source, target_path, target):
    source_path = os.path.join(tbk_tool_path, source)
    target_copy_path = os.path.join(target_path, target)
    copyfile(source_path, target_copy_path)
    log.info(f" |  copied: {source_path}")
    log.info(f" |- to: {target_copy_path}")

    return target_copy_path


if __name__ == "__main__":
    # parse params from command line and run
    print(sys.argv)
    working_root = str(sys.argv[1])
    tmp_output_folder= str(sys.argv[2])
    tbk_result_dir = str(sys.argv[3])
    tbk_tool_path = str(sys.argv[4])
    vhm_10m = str(sys.argv[5])
    vhm_150cm = str(sys.argv[6])
    coniferous_raster = str(sys.argv[7])
    del_tmp = (str(sys.argv[8]).lower() in ['true', '1', 't'])

    # run create project function (standalone: needs its own QgsApplication)
    logging.basicConfig(level=logging.INFO)
    qgs = QgsApplication([], False)
    qgs.initQgis()
    create_project(working_root, tmp_output_folder, tbk_result_dir, tbk_tool_path, vhm_10m, vhm_150cm, coniferous_raster,
                   del_tmp)
    qgs.exitQgis()
