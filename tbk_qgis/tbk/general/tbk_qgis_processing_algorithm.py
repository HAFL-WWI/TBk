# #####################################################################
# Base class for TBk core sub-algorithms designed for inheritance to minimize code repetition across child algorithms,
# allowing them to leverage shared functions efficiently.
# 30.05.2024
# (C) Dominique Weber, Christoph Schaller, David Coutrot, HAFL
# #####################################################################

import logging
import os
import sys
from datetime import datetime
from types import SimpleNamespace
from qgis.core import (QgsProcessingAlgorithm,
                       QgsProcessingParameterDefinition,
                       QgsProcessingParameterString,
                       QgsProcessingException)
from tbk_qgis.tbk.general.persistence_utility import read_dict_from_toml_file
from tbk_qgis.tbk.general.tbk_utilities import dict_diff, ensure_dir, find_grass_algorithm, grass_missing_message
from tbk_qgis.tbk.general.tbk_version_info import format_tbk_version, format_environment_lines


class _TBkDynamicConsoleHandler(logging.StreamHandler):
    """
    A console log handler that resolves sys.stderr fresh on every emit(), instead of binding
    to whatever stream (if any) was live when the handler was created.

    QGIS only installs a real stdout/stderr writer once its Python Console panel has been
    opened; before that (and possibly between separate algorithm runs), sys.stderr can be
    None. A plain logging.StreamHandler binds its stream once at construction, so if it grabs
    a None/dead stream it stays silently broken for the rest of the session - every log call
    then prints "Logging error: 'NoneType' object has no attribute 'write'" instead of the
    actual message. This handler just looks up sys.stderr again each time and skips quietly
    if it's still unavailable, so it starts working the moment a real console appears.
    """
    def emit(self, record):
        self.stream = sys.stderr
        if self.stream is None:
            return
        super().emit(record)


class _TBkFileFormatter(logging.Formatter):
    """
    Log file formatter that prints the source file's basename (not the full plugin-install
    path, which is 100+ characters of noise) as a one-line separator only when it changes from
    the previous record - not on every single line. Without this, a tight loop logging many
    times from the same call site (e.g. classification progress) repeats the exact same
    "{C:\\Users\\...\\tool_x.py:501}" tag dozens of times in a row, making the file unreadable.
    """
    def __init__(self):
        super().__init__(datefmt='%H:%M:%S')
        self._last_basename = None

    def format(self, record):
        timestamp = self.formatTime(record, self.datefmt)
        basename = os.path.basename(record.pathname)
        header = ''
        if basename != self._last_basename:
            self._last_basename = basename
            header = f'[{timestamp}] --- {basename} ---\n'

        text = header + f'[{timestamp}] {record.levelname} - {record.getMessage()}'
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self.formatException(record.exc_info)
            text += '\n' + record.exc_text
        return text


class TBkProcessingAlgorithm(QgsProcessingAlgorithm):
    """
    A base class for the core TBk algorithms. It can be inherited, so that each child algorithm can use its functions.
    """

    GDAL_CREATE_OPTIONS = 'gdal_create_options'
    _GDAL_CREATE_OPTIONS_DEFAULT = 'COMPRESS=DEFLATE|PREDICTOR=2|ZLEVEL=9'

    # GRASS algorithms (short names) a tool always needs; checked in prepareAlgorithm() so a run
    # without GRASS stops right away instead of in the middle of the workflow
    REQUIRED_GRASS_ALGORITHMS = ()

    def _add_gdal_create_options_parameter(self):
        parameter = QgsProcessingParameterString(
            self.GDAL_CREATE_OPTIONS,
            'GDAL raster creation options (pipe-separated key=value pairs)',
            defaultValue=self._GDAL_CREATE_OPTIONS_DEFAULT
        )
        self._add_advanced_parameter(parameter)

    def prepareAlgorithm(self, parameters, context, feedback):
        """
        QGIS hook, called by QGIS before processAlgorithm() for every run of every TBk tool (also for
        child algorithms). Reports the TBk version (plugin version + git commit, see tbk_version_info.py)
        once per run in the UI and keeps a header (versions + input parameters) on the algorithm object,
        which _configure_logging writes to the log file. The version report never fails the run; a
        missing GRASS algorithm from REQUIRED_GRASS_ALGORITHMS does.
        Child algorithms skip this: their context is already marked by the run's _configure_logging.
        The header is kept on self, not on the context: in QGIS Desktop the context reaching
        prepareAlgorithm() can be a different Python wrapper than the one in processAlgorithm(), so
        attributes set on it here are lost (found 2026-11-26; headless processing.run is not affected).
        Not to be confused with prepare() below, which TBk tools call themselves to apply the config file.
        """
        try:
            if getattr(context, '_tbk_run_log_path', None) is None and \
                    getattr(context, '_tbk_version_line', None) is None:
                self._tbk_version_line = format_tbk_version()
                feedback.pushInfo(self._tbk_version_line)
                self._store_run_header(parameters, context)
        except Exception as e:
            feedback.pushWarning(f'Could not determine the TBk version: {e}')
        for alg in self.REQUIRED_GRASS_ALGORITHMS:
            if find_grass_algorithm(alg) is None:
                raise QgsProcessingException(grass_missing_message(alg))
        return True

    def _get_version_line(self, context):
        """The run's 'TBk version: ...' line (see prepareAlgorithm), for writing it into outputs."""
        return getattr(self, '_tbk_version_line', None) or getattr(context, '_tbk_version_line', None) \
            or format_tbk_version()

    def _update_run_header(self, parameters, context):
        """
        Rebuilds the pending header with the effective parameters (after config file overrides), if this
        algorithm started the run and the header has not been written to the log file yet.
        """
        if getattr(self, '_tbk_run_header', None) is not None:
            self._store_run_header(parameters, context)

    def prepare(self, parameters, context, feedback):
        """
        todo
        """
        # get configuration file path
        config_path = str(self.parameterAsFile(parameters, self.CONFIG_FILE, context))
        if config_path:
            # Set input parameters from config file
            try:
                config = read_dict_from_toml_file(config_path)

                # compare config file parameters and tool parameters
                config_removed, config_added, config_changed = dict_diff(parameters, config)

                # apply config_file to parameters (overwrite values in parameters if they have an entry in
                # config_file values)
                parameters.update(config)

                feedback.pushInfo('Read config file: ')
                feedback.pushInfo('Parameters overwritten through provided config file:')
                feedback.pushInfo(f'{list(config_changed.keys())}')
                feedback.pushInfo('Parameters not contained in config file (using values from tool-dialog/defaults):')
                feedback.pushInfo(f'{list(config_removed.keys())}')
                feedback.pushInfo('Unused config file parameters:')
                feedback.pushInfo(f'{list(config_added.keys())}')
            except FileNotFoundError:
                raise QgsProcessingException(f"The configuration file was not found at this location: {config_path}")

        self._update_run_header(parameters, context)
        return True

    def _store_run_header(self, parameters, context):
        """
        Builds the header for the log file (TBk version, QGIS/library versions, start time, input
        parameters after config file overrides, like the QGIS Processing dialog shows it) and keeps it
        on self. _configure_logging writes it to the log file once logging is configured.
        """
        try:
            inputs = self.asMap(parameters, context)['inputs']  # layers resolved to their source paths
        except Exception:
            inputs = parameters
        lines = ['==================== TBk processing run ====================',
                 self._get_version_line(context),
                 *format_environment_lines(),
                 f"Algorithm started at: {datetime.now().isoformat(timespec='seconds')}",
                 f"Algorithm '{self.displayName()}' starting...",
                 'Input parameters (after config file overrides):']
        lines += [f'  {key} = {inputs[key]!r}' for key in sorted(inputs)]
        lines.append('============================================================')
        self._tbk_run_header = '\n'.join(lines)

    @staticmethod
    def _get_result_dir(output_root):
        """
        Return the output directory path
        """
        # Set up directory with timestamp in output_root
        time = datetime.now().strftime("%Y%m%d-%H%M")
        result_directory = os.path.join(output_root, time)

        ensure_dir(result_directory)

        return result_directory

    @staticmethod
    def _get_bk_output_dir(result_directory):
        """
        Return the output folder for the data related to stand map processing
        """
        bk_output = os.path.join(result_directory, 'bk_process')
        ensure_dir(bk_output)

        return bk_output

    @staticmethod
    def _get_dg_output_dir(result_directory):
        """
        Return the output folder for the data related to crown coverage processing
        """
        dg_output = os.path.join(result_directory, 'dg_layers')
        ensure_dir(dg_output)

        return dg_output

    @staticmethod
    def _get_tmp_output_path(working_root):
        """
            Return the temporary output folder path
        """
        tmp_output_path = os.path.join(working_root, "tmp")
        return tmp_output_path

    def _configure_logging(self, output_folder_path, logfile_name, context=None):
        """
        Configure logging.

        The root logger persists for the whole QGIS session, so a naive "only configure once"
        guard makes every run after the first silently log to the FIRST run's file/folder
        (see GitHub issue #6). Instead, the TBk-managed handlers are (re)created whenever a new
        run starts (i.e. the requested log file differs from the currently configured one), and
        left untouched for repeated calls within the same run.

        `context` scopes "same run" across nested/child algorithm calls: every processing.run()
        call within one run shares the same QgsProcessingContext, so the first call to reach
        here for a given context wins and stamps its resolved log path onto it; every later call
        sharing that context reuses that path unconditionally, even if it would otherwise
        compute a different one. Without this, a nested call whose own working_root differs from
        the run's (e.g. Generate BK Regionwise's per-region calls, each under their own
        bk_process/regions/<X>/ subdirectory) would silently steal the shared root-logger file
        handler for its own duration, scattering the enclosing run's log lines across multiple
        per-region files instead of one consolidated log (found 2026-09-04). Callers that don't
        pass a context (context=None) fall back to the original per-call path comparison.

        See _TBkDynamicConsoleHandler for why the console handler also needs to resolve its
        stream dynamically rather than just being recreated here.

        Also disables logging.raiseExceptions: even with the TBk-managed handlers fixed, QGIS/
        Processing itself (or another already-loaded plugin) can leave its own, non-TBk-managed
        handler attached to the root logger with a dead stream from very early startup - one we
        don't own and can't fix, and which survives even a full QGIS restart. Every log call
        still reaches our own handler correctly (confirmed: the properly formatted message is
        printed right after the noise), but that foreign handler's failure otherwise prints a
        "Logging error" traceback for every single message. Disabling raiseExceptions is the
        standard way to silence a logging handler's own internal errors without touching
        handlers this plugin doesn't own.
        """
        logging.raiseExceptions = False

        logfile_tmp_path = str(os.path.join(output_folder_path, logfile_name))

        if context is not None and getattr(context, '_tbk_run_log_path', None) is not None:
            # Already inside a run anchored to its own log path - never redirect away from it,
            # regardless of what this particular (possibly nested) call would compute on its own.
            return

        # Get the root logger
        logger = logging.getLogger()
        logger.setLevel(logging.DEBUG)

        existing_file_handler = next(
            (h for h in logger.handlers if getattr(h, '_tbk_managed_file', False)), None)
        if existing_file_handler and \
                os.path.abspath(existing_file_handler.baseFilename) == os.path.abspath(logfile_tmp_path):
            self._start_run_log(context, logfile_tmp_path)
            return  # already configured for this exact run

        # Starting a new run: drop any previously-attached TBk handlers (stale file path and/or
        # stale console stream) before (re)creating both.
        for handler in list(logger.handlers):
            if getattr(handler, '_tbk_managed_file', False) or getattr(handler, '_tbk_managed_console', False):
                logger.removeHandler(handler)
                handler.close()

        # Set up logging to file
        # The log is appended to the existing log or a new file is created if file does not exist (mode = 'a')
        file_handler = logging.FileHandler(logfile_tmp_path, mode='a')
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(_TBkFileFormatter())
        file_handler._tbk_managed_file = True
        logger.addHandler(file_handler)

        # Set up logging to console (see _TBkDynamicConsoleHandler for why a plain
        # logging.StreamHandler is not used here)
        console_formatter = logging.Formatter('%(name)-12s: %(levelname)-8s %(message)s')
        console = _TBkDynamicConsoleHandler()
        console.setLevel(logging.DEBUG)
        console.setFormatter(console_formatter)
        console._tbk_managed_console = True
        logger.addHandler(console)

        self._start_run_log(context, logfile_tmp_path)

    def _start_run_log(self, context, logfile_tmp_path):
        """
        This algorithm owns the run's log: anchor the log path on the context, mark the context with the
        version line (so child algorithms neither repeat it in the UI nor need to look it up again) and
        write the pending header (see prepareAlgorithm) as the first entry of the run.
        """
        self._stamp_run_log_path(context, logfile_tmp_path)
        version_line = getattr(self, '_tbk_version_line', None)
        if context is not None and version_line:
            try:
                context._tbk_version_line = version_line
            except Exception:
                pass  # see _stamp_run_log_path
        run_header = getattr(self, '_tbk_run_header', None)
        if run_header:
            logging.getLogger('TBk').info(run_header)
            self._tbk_run_header = None  # written once

    @staticmethod
    def _stamp_run_log_path(context, logfile_tmp_path):
        """
        Records the log path that owns the current run onto `context`, so nested calls sharing
        that context (see _configure_logging) reuse it instead of redirecting. Best-effort: some
        SIP-wrapped objects may not support arbitrary attribute assignment, in which case this
        silently no-ops and callers fall back to per-call path comparison as before.
        """
        if context is None:
            return
        try:
            context._tbk_run_log_path = logfile_tmp_path
        except Exception:
            pass

        # todo: The QgisHandler messages are not displayed in the QGIS log.
        # # set up logging to QGIS feedback
        # qgis_console = QgisHandler(feedback)
        # qgis_console.setLevel(logging.DEBUG)
        # # add the handler to the root logger
        # logging.getLogger().addHandler(console)

    @staticmethod
    def _log_milestone(feedback, log, message):
        """
        A milestone-level message: a sub-tool starting/finishing, or a major phase transition on
        a genuinely long-running step. Goes to both the Processing Log panel (feedback) and the
        file/console (logging), unlike fine-grained substep narration, which should just call
        log.debug()/log.info() directly without this helper - that keeps the panel to progress
        on longer tasks rather than every little subtask, while the file/console still see both.

        stacklevel=2 makes the log record attribute to the caller's source location rather than
        this helper's - otherwise every milestone would show a "--- tbk_qgis_processing_algorithm.py
        ---" file-change header in the log file (see _TBkFileFormatter) immediately followed by
        one switching right back to the calling tool's own file, adding noise instead of removing it.
        """
        feedback.pushInfo(message)
        log.info(message, stacklevel=2)

    @staticmethod
    def _check_tif_extension(file, input_name):
        """
        Check if the file has a .tiff/tif extension.
        """
        if not file.endswith(('.tiff', '.tif')):
            raise QgsProcessingException(f"{input_name} must be a TIFF file")

    def _add_advanced_parameter(self, parameter):
        """
        Add an advanced parameter
        """
        parameter.setFlags(parameter.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        return self.addParameter(parameter)

    def _add_hidden_parameter(self, parameter):
        """
        Add a hidden parameter
        """
        parameter.setFlags(parameter.flags() | QgsProcessingParameterDefinition.FlagHidden)
        return self.addParameter(parameter)

    def _sort_parameters(self, order):
        """
        Sort the parameters added so far by a list of parameter names (= input order in the dialog, advanced
        parameters are shown in their own section). Parameters missing in the list follow at the end.
        Call it at the end of initAlgorithm().
        """
        rank = {name: i for i, name in enumerate(order)}
        definitions = [p.clone() for p in self.parameterDefinitions()]
        for p in definitions:
            self.removeParameter(p.name())
        for p in sorted(definitions, key=lambda p: rank.get(p.name(), len(rank))):
            self.addParameter(p)

    def _extract_context_params(self, parameters, context):
        """
        Get the user inputs from the algorithm context. The parameters dict contains layer in-memory values but not
        their source path. This function allows to get usable parameters (i.e. with layer source path).
        """
        inputs_dict = self.asMap(parameters, context)['inputs']
        return SimpleNamespace(**inputs_dict)

    def displayName(self):
        """
        Returns the translated algorithm name, which should be used for any
        user-visible display of the algorithm name.
        """
        return self.name()

    def group(self):
        """
        Returns the name of the group this algorithm belongs to. This string
        should be localised.
        """
        return 'TBk core'

    def groupId(self):
        """
        Returns the unique ID of the group this algorithm belongs to. This
        string should be fixed for the algorithm, and must not be localised.
        The group id should be unique within each provider. Group id should
        contain lowercase alphanumeric characters only and no spaces or other
        formatting characters.
        """
        return 'tbkcore'
