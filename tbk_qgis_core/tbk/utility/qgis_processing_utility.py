# -*- coding: utf-8 -*-
# *************************************************************************** #
# Helper Classes and Functions for QGIS Processing.
#
# (C) Hannes Horneber, Christoph Schaller (BFH-HAFL)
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
# This will get replaced with a git SHA1 when you do a git archive
__revision__ = '$Format:%H$'

import logging
import sys


class _TBkDynamicConsoleHandler(logging.StreamHandler):
    """
    Console log handler that looks up sys.stderr on every emit(). QGIS only installs a real
    stderr once its Python console has been opened; before that sys.stderr can be None, and a
    plain StreamHandler bound to it prints "Logging error" for every message (ported from
    dev/modularized 023877c).
    """
    def emit(self, record):
        self.stream = sys.stderr
        if self.stream is None:
            return
        super().emit(record)


def configure_run_logging(logfile_path, feedback, header=None):
    """
    Sets up logging for one TBk run: log file, console and QGIS feedback (ported from
    dev/modularized 023877c/afc9291, simplified).

    The root logger lives for the whole QGIS session. logging.basicConfig() only works for the
    first run (later runs logged into the first run's file), and handlers added per run piled up,
    including QgisHandlers still holding the feedback object of an earlier, finished run. So the
    handlers of a previous run are removed first; remove_run_logging() removes them at the end.

    :param header: optional text written at the top of the log file (TBk version, parameters)
    """
    logging.raiseExceptions = False  # foreign handlers with a dead stream must not print tracebacks
    remove_run_logging()
    if header:
        with open(logfile_path, 'a', encoding='utf-8') as f:
            f.write(header + '\n')

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    file_handler = logging.FileHandler(logfile_path, mode='a', encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(
        '[%(asctime)s] {%(pathname)s:%(lineno)d} %(levelname)s - %(message)s', datefmt='%H:%M:%S'))

    console = _TBkDynamicConsoleHandler()
    console.setLevel(logging.DEBUG)
    console.setFormatter(logging.Formatter('%(name)-12s: %(levelname)-8s %(message)s'))

    qgis_console = QgisHandler(feedback)
    qgis_console.setLevel(logging.DEBUG)

    for handler in (file_handler, console, qgis_console):
        handler._tbk_managed = True
        root.addHandler(handler)


def remove_run_logging():
    """Removes the handlers added by configure_run_logging (closes the log file)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, '_tbk_managed', False):
            root.removeHandler(handler)
            handler.close()


# Helper class that implements an interface for using the QGIS feedback in the logging context
class QgisHandler(logging.Handler):
    feedback = None

    def __init__(self, feedback, *args, **kwargs):
        super(QgisHandler, self).__init__(*args, **kwargs)
        self.feedback = feedback

    def emit(self, record):
        try:
            message = self.format(record)
            # Don't do anything if the StreamHandler does not exist
            if message == None:
                return
            self.feedback.pushInfo(message)
        except (KeyboardInterrupt, SystemExit):
            raise
        except:
            self.handleError(record)

        # QgsMessageLog.logMessage("File "+ii.source()+": all pixels set to no data", tag="Raster Processing", level=QgsMessageLog.INFO )

    # def format(self, record):
    #    try:
    #        message = logging.StreamHandler.format(self, record)
    #    # Catch the case when there is a zombie logger, when re-launching
    #    #  the simulation with 'p'.
    #    # This seems to be caused by an incorrect cleaning on the Builder
    #    except AttributeError as detail:
    #        return None
#
#    return message