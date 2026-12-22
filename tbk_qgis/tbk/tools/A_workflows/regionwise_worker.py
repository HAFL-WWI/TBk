"""
Worker process of «Generate BK Regionwise» with n_workers > 1 (see _run_regions_parallel in
tool_mainTBk_regionwise.py): starts a headless QGIS, registers the TBk and GRASS providers and processes
one region with _process_region() (or, for job['task'] == 'local_density', its local densities with
_process_region_local_density()).

Usage: <python of the running QGIS> regionwise_worker.py <region_worker_job.json>

The job file holds the region job, the (JSON-serialized) workflow parameters, the QGIS prefix path, the
folder containing the tbk_qgis package and the sys.path of the calling QGIS. The environment (PATH, GDAL,
PROJ, GRASS ...) is inherited from the calling QGIS process. Output goes to stdout (region_worker.log).
Exit code 0 = region done, 1 = error.
"""
import json
import os
import sys
import threading
import time
import traceback


def _parent_alive(pid):
    """True while the calling QGIS process is running (os.kill(pid, 0) would terminate it on Windows)."""
    if os.name == 'nt':
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        exit_code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        kernel32.CloseHandle(handle)
        return exit_code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _watch_parent(pid):
    """Stop this worker if the calling QGIS process is gone (crash, killed), instead of running on orphaned."""
    while True:
        time.sleep(10)
        if not _parent_alive(pid):
            print(f"Calling QGIS process {pid} is gone, stopping this worker", flush=True)
            os._exit(3)


def main(job_file):
    with open(job_file, encoding='utf-8') as f:
        spec = json.load(f)

    if spec.get('parent_pid'):
        threading.Thread(target=_watch_parent, args=(spec['parent_pid'],), daemon=True).start()

    # same tbk_qgis code as the calling QGIS, plus its Python paths (qgis, processing, grassprovider)
    sys.path.insert(0, spec['plugin_root'])
    prefix_path = spec['prefix_path']
    for path in spec['sys_path'] + [os.path.join(prefix_path, 'python'),
                                    os.path.join(prefix_path, 'python', 'plugins')]:
        if path and path not in sys.path:
            sys.path.append(path)

    from qgis.core import QgsApplication, QgsProcessingContext, QgsProcessingFeedback, QgsProject

    QgsApplication.setPrefixPath(prefix_path, True)
    qgs = QgsApplication([], False)
    qgs.initQgis()

    from processing.core.Processing import Processing
    Processing.initialize()
    registry = QgsApplication.processingRegistry()

    from tbk_qgis.tbk_qgis_provider import TBkProvider
    tbk_provider = TBkProvider()  # keep a reference, else it is garbage-collected
    registry.addProvider(tbk_provider)
    grass_provider = None
    if registry.providerById('grass') is None and registry.providerById('grass7') is None:
        try:
            from grassprovider.grass_provider import GrassProvider
        except ImportError:  # QGIS < 3.36
            from processing.algs.grass7.Grass7AlgorithmProvider import Grass7AlgorithmProvider as GrassProvider
        grass_provider = GrassProvider()
        registry.addProvider(grass_provider)

    from tbk_qgis.tbk.tools.A_workflows.tool_mainTBk_regionwise import _process_region, \
        _process_region_local_density

    class PrintFeedback(QgsProcessingFeedback):
        """Writes all messages to stdout (the region's worker log)."""
        def setProgressText(self, text):
            print(text, flush=True)

        def pushInfo(self, info):
            print(info, flush=True)

        def pushCommandInfo(self, info):
            print(info, flush=True)

        def pushDebugInfo(self, info):
            print(info, flush=True)

        def pushConsoleInfo(self, info):
            print(info, flush=True)

        def pushWarning(self, warning):
            print(f"WARNING: {warning}", flush=True)

        def reportError(self, error, fatalError=False):
            print(f"ERROR: {error}", flush=True)

    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    feedback = PrintFeedback()

    # GRASS/GDAL/native algorithms report only progress (no log lines, sometimes for hours): touch the
    # heartbeat file on progress so the parent's stall watchdog sees the worker is alive
    heartbeat = spec.get('heartbeat')
    last_beat = [0.0]

    def beat(_progress):
        if time.time() - last_beat[0] > 30:
            last_beat[0] = time.time()
            try:
                with open(heartbeat, 'a'):
                    pass
                os.utime(heartbeat, None)
            except OSError:
                pass

    if heartbeat:
        feedback.progressChanged.connect(beat)

    job = spec['job']
    start = time.time()
    print(f"Region {job['region_name']} ({job['index']}/{job['total']}), worker pid {os.getpid()}, "
          f"python {sys.executable}", flush=True)
    if job.get('task', 'region') == 'local_density':
        _process_region_local_density(job, context, feedback, lambda line: print(line, flush=True))
    else:
        _process_region(job, spec['parameters'], context, feedback, lambda line: print(line, flush=True))
    print(f"Region {job['region_name']} done ({time.time() - start:.0f} s)", flush=True)


if __name__ == '__main__':
    try:
        main(sys.argv[1])
        exit_code = 0
    except BaseException:
        traceback.print_exc()
        exit_code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    # skip the QGIS/Qt teardown (exitQgis), which can crash or hang at the end of headless runs
    os._exit(exit_code)
