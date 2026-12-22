# todo
import logging
import os

import processing
from PyQt5.QtCore import QCoreApplication
from qgis.core import (QgsProcessing,
                       QgsProcessingException,
                       QgsProcessingParameterBoolean,
                       QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterField,
                       QgsProcessingParameterFile,
                       QgsProcessingParameterFileDestination,
                       QgsProcessingParameterNumber,
                       QgsProcessingParameterString)
from tbk_qgis.tbk.general.tbk_utilities import ensure_dir, copy_vector_file
from tbk_qgis.tbk.tools.E_postproc_attributes.tbk_qgis_processing_algorithm_toolsE import TBkProcessingAlgorithmToolE


class TBkAppendStandAttributesAlgorithm(TBkProcessingAlgorithmToolE):
    """
    todo
    """
    # ------- Define Constants -------#
    # Constants used to refer to parameters and outputs.

    # These constants will be used when calling the algorithm from another algorithm,
    # or when calling from the QGIS console.

    # Folder for storing all input files and saving output files
    RESULT_DIR = "result_dir"
    # File storing configuration parameters
    CONFIG_FILE = "config_file"

    # Default log file name
    LOGFILE_NAME = "logfile_name"

    INPUT_TO_ATTRIBUTE = "input_to_attribute"
    OUTPUT_ATTRIBUTED = "stands_dg_nh_vegZone"

    # Additional parameters
    # Delete temporary files and fields
    DEL_TMP = "del_tmp"

    # VegZone parameters
    # Default Vegetation Zone
    VEGZONE_DEFAULT = "vegZoneDefault"
    # Vegetation Zone layer (polygons) for spatial join
    VEGZONE_LAYER = "vegZoneLayer"
    # Vegetation Zone Code field (in layer)
    VEGZONE_LAYER_FIELD = "vegZoneLayerField"
    # Default Forest Site Category
    FORESTSITE_DEFAULT = "forestSiteDefault"
    # Forest Site Category layer (polygons) for spatial join
    FORESTSITE_LAYER = "forestSiteLayer"
    # Forest Site Category field (in layer)
    FORESTSITE_LAYER_FIELD = "forestSiteLayerField"

    def initAlgorithm(self, config=None):
        """
        Here we define the inputs and output of the algorithm, along with some other properties.
        """
        # --- Handle config argument

        # Indicates whether the tool is running in standalone or modularized mode, and adjusts the GUI/behavior if needed.
        is_standalone_context = config.get('is_standalone_context') if config else True

        # --- Parameters

        # Config file containing all parameter key-value pairs
        self.addParameter(QgsProcessingParameterFile(self.CONFIG_FILE,
                                                     'Configuration file to set the algorithm parameters. The bellow '
                                                     'non-optional parameters must still be set but will not be used.',
                                                     extension='toml',
                                                     optional=True))

        # Not needed in a modular context; can use the previous algorithm's output directly
        if is_standalone_context:
            self.addParameter(QgsProcessingParameterFile(self.RESULT_DIR,
                                                         "Directory containing all TBk output folders and files. This "
                                                         "folder must contain the previous generated data",
                                                         behavior=QgsProcessingParameterFile.Folder))
            # Input stand map to be merged
            self.addParameter(
                QgsProcessingParameterFeatureSource(self.INPUT_TO_ATTRIBUTE, "Input layer to join to",
                                                    [QgsProcessing.TypeVectorPolygon],
                                                    optional=True))
            # Output
            self.addParameter(
                QgsProcessingParameterFileDestination(self.OUTPUT_ATTRIBUTED, "Output",
                                                      "GPKG files (*.gpkg)",
                                                      optional=True))

        # --- Advanced Parameters

        # Fields for Vegetation Zone
        self._add_advanced_parameter(QgsProcessingParameterNumber(self.VEGZONE_DEFAULT, self.tr(
            "Vegetation Zone default (Code).\nWill be applied if no vegetation zone can be assigned from VegZone layer."
            "\n1 - hyperinsubric, 2/3 - colline /with beech, 4 - submontane, "
            "\n5 - lower montane, 6 - upper montane, 8 - high montane, 9 - sub alpine"
        ), type=QgsProcessingParameterNumber.Integer, defaultValue=2))

        self._add_advanced_parameter(
            QgsProcessingParameterFeatureSource(self.VEGZONE_LAYER, self.tr("Vegetation Zone layer"),
                                                [QgsProcessing.TypeVectorPolygon], optional=True))

        self._add_advanced_parameter(
            QgsProcessingParameterField(self.VEGZONE_LAYER_FIELD, 'Vegetation Zone Code field (in layer)',
                                        type=QgsProcessingParameterField.Numeric,
                                        parentLayerParameterName=self.VEGZONE_LAYER, allowMultiple=False,
                                        defaultValue='Code', optional=True))

        # Fields for Forest Site Category
        self._add_advanced_parameter(
            QgsProcessingParameterString(self.FORESTSITE_DEFAULT, self.tr("Forest Site Category (Code, e.g. 7a)"),
                                         optional=True))

        self._add_advanced_parameter(
            QgsProcessingParameterFeatureSource(self.FORESTSITE_LAYER, self.tr("Forest Site Category layer"),
                                                [QgsProcessing.TypeVectorPolygon], optional=True))

        self._add_advanced_parameter(
            QgsProcessingParameterField(self.FORESTSITE_LAYER_FIELD, 'Forest Site Category field (in layer)',
                                        type=QgsProcessingParameterField.Any,
                                        parentLayerParameterName=self.FORESTSITE_LAYER, allowMultiple=False,
                                        optional=True))

        # Additional parameters
        self._add_advanced_parameter(QgsProcessingParameterString(self.LOGFILE_NAME, "Log File Name (.log)",
                                                                  defaultValue="tbk_processing.log", optional=True))

        self._add_advanced_parameter(QgsProcessingParameterBoolean(self.DEL_TMP, "Delete temporary files and fields",
                                                                   defaultValue=True, optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        """
        Here is where the processing itself takes place.
        """
        # --- Extract input parameters
        params = self._extract_context_params(parameters, context)

        # Handle the working root and temp output folders
        # todo: do the same for the other algorithms:
        working_root = self._get_bk_output_dir(params.result_dir)
        ensure_dir(working_root)
        tmp_output_folder = self._get_tmp_output_path(working_root)
        ensure_dir(tmp_output_folder)

        # Set the logger
        self._configure_logging(working_root, params.logfile_name, context)
        log = logging.getLogger(self.name())
        log.debug("--------------------------------------------")
        log.debug("START Appending attributes...")

        # Check that the necessary files are provided
        if params.vegZoneLayer and not params.vegZoneLayerField:
            raise QgsProcessingException("vegZoneLayer provided but no vegZoneLayerField for join")

        if params.forestSiteLayer and not params.forestSiteLayerField:
            raise QgsProcessingException("forestSiteLayer provided but no forestSiteLayerField for join")

        stands_file_join = params.input_to_attribute

        # --- Append attributes from join layers
        self._log_milestone(feedback, log, 'Append attributes from join layers')
        # join VegZone if layer is provided
        if params.vegZoneLayer:
            log.debug(f"Joining {params.vegZoneLayer}::FIELD:{params.vegZoneLayerField} for vegZone_Code")
            joined_path = os.path.join(tmp_output_folder, "TBk_Bestandeskarte_VegZone1_joined.gpkg")
            renamed_path = os.path.join(tmp_output_folder, "TBk_Bestandeskarte_VegZone2_renamed.gpkg")
            stands_file_join = self.join_and_rename(joined_path,
                                                    renamed_path,
                                                    stands_file_join,
                                                    params.vegZoneLayer,
                                                    params.vegZoneLayerField,
                                                    'VegZone',
                                                    'VegZone_Code',
                                                    context,
                                                    feedback)
        else:
            log.debug(f"Fill vegZone_Code with default value: {params.vegZoneLayerField}")

        # create field VegZone_Code (if not already existent through join) and fill (NULL values) with default
        stands_file_appended = os.path.join(tmp_output_folder, "TBk_Bestandeskarte_VegZone3.gpkg")
        formula = f'if("VegZone_Code","VegZone_Code", {params.vegZoneDefault})'
        processing.run("native:fieldcalculator", {
            'INPUT': stands_file_join,
            'FIELD_NAME': 'VegZone_Code', 'FIELD_TYPE': 1, 'FIELD_LENGTH': 0, 'FIELD_PRECISION': 0,
            'FORMULA': formula, 'OUTPUT': stands_file_appended}, context=context, feedback=feedback, is_child_algorithm=True)
        stands_file_join = stands_file_appended  # pass file with appends on as new input

        if feedback.isCanceled():
            return {self.OUTPUT_ATTRIBUTED: stands_file_join}

        # join forestSite if layer is provided
        if params.forestSiteLayer:
            log.debug(f"Joining {params.forestSiteLayer}::FIELD:{params.forestSiteLayerField} for ForestSite")
            joined_path = os.path.join(tmp_output_folder, "TBk_Bestandeskarte_ForestSite1_joined.gpkg")
            renamed_path = os.path.join(tmp_output_folder, "TBk_Bestandeskarte_ForestSite2_renamed.gpkg")
            stands_file_join = self.join_and_rename(joined_path,
                                                    renamed_path,
                                                    stands_file_join,
                                                    params.forestSiteLayer,
                                                    params.forestSiteLayerField,
                                                    'ForestSite',
                                                    'ForestSite',
                                                    context,
                                                    feedback)

        if (params.forestSiteDefault is not None) and params.forestSiteDefault != "" and not feedback.isCanceled():
            log.debug(f"Fill ForestSite with default value: {params.forestSiteDefault}")
            # create field ForestSite_Code (if not already existent through join) and fill (NULL values) with default
            stands_file_forest_site = os.path.join(tmp_output_folder, "TBk_Bestandeskarte_ForestSite3.gpkg")
            formula = f'if("ForestSite","ForestSite", \'{params.forestSiteDefault}\')'
            processing.run("native:fieldcalculator", {
                'INPUT': stands_file_appended,
                'FIELD_NAME': 'ForestSite', 'FIELD_TYPE': 2, 'FIELD_LENGTH': 80, 'FIELD_PRECISION': 0,
                'FORMULA': formula, 'OUTPUT': stands_file_forest_site}, context=context, feedback=feedback, is_child_algorithm=True)
            stands_file_join = stands_file_forest_site  # pass file with appends on as new input

        output_path = params.stands_dg_nh_vegZone
        copy_vector_file(stands_file_join, output_path, context, feedback)
        log.debug("DONE!")
        log.debug(f"Output: {output_path}")
        return {self.OUTPUT_ATTRIBUTED: output_path}

    def join_and_rename(self,
                        joined_path: str,
                        renamed_path: str,
                        input_layer: str,
                        join_layer: str,
                        join_field: str,
                        prefix: str,
                        renamed_field: str,
                        context=None,
                        feedback=None) -> str:

        param = {'layer_to_join_attribute_on': input_layer,
                 'attribute_layer': join_layer,
                 'fields_to_join': [join_field],
                 'joined_attributes_prefix': f"{prefix}_",
                 'OUTPUT': joined_path}
        processing.run("TBk:Optimized Spatial Join", param, context=context, feedback=feedback, is_child_algorithm=True)

        # If the field has already the correct name, it is not necessary to rename it
        joined_field = f"{prefix}_{join_field}"
        if joined_field == renamed_field:
            return joined_path

        if feedback is not None and feedback.isCanceled():
            return joined_path

        processing.run("native:renametablefield", {
            'INPUT': joined_path,
            'FIELD': joined_field, 'NEW_NAME': renamed_field,
            'OUTPUT': renamed_path}, context=context, feedback=feedback, is_child_algorithm=True)

        return renamed_path

    def createInstance(self):
        """
        Returns a new algorithm instance
        """
        return TBkAppendStandAttributesAlgorithm()

    def name(self):
        """
        Returns the algorithm name, used for identifying the algorithm. This
        string should be fixed for the algorithm, and must not be localised.
        The name should be unique within each provider. Names should contain
        lowercase alphanumeric characters only and no spaces or other
        formatting characters.
        """
        return 'Append stand attributes'

    # todo
    def shortHelpString(self):
        """
        Returns a localised short help string for the algorithm.
        """
        return ('')

    def tr(self, string):
        return QCoreApplication.translate('Processing', string)
