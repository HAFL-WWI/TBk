######################################################################
# Functions for forest stand map processing
# 07.02.2025
# (C) Raffael Bienz
#
# Stands are lists of (geometry, ES) per perimeter part, ES = stage of stand development
######################################################################
import numpy as np
from qgis.core import (QgsVectorLayer,
                        QgsFeature,
                        QgsGeometry,
                        QgsVectorFileWriter,
                        QgsProject,
                        QgsWkbTypes)
import processing
from tbk_qgis.tbk.general.tbk_utilities import run_grass_algorithm, getVectorSaveOptions
from tbk_qgis.tbk.tools.C_stand_delineation.bk_ag.vhm_processing import (cut_and_reclassify_vhm,
                                                                         focal,
                                                                         sieve,
                                                                         array_to_polygons,
                                                                         polygons_to_array)

# Distance between the perimeter parts in shifted layers (see shift_parts)
PART_GAP = 100

def single_polygons(geometry):
    '''Takes a geometry as input. Returns its polygons as list of single geometries (without lines and points).'''
    return [g for g in geometry.asGeometryCollection()
            if g.type() == QgsWkbTypes.PolygonGeometry and not g.isEmpty()]

def clip(polygons, mask):
    '''Takes a list of (geometry, ES) and a mask geometry as inputs. Returns the single polygons within the mask.'''
    clipped = []
    engine = QgsGeometry.createGeometryEngine(mask.constGet())
    engine.prepareGeometry()
    for geometry, es in polygons:
        if engine.contains(geometry.constGet()):
            parts = single_polygons(geometry)
        elif engine.intersects(geometry.constGet()):
            parts = single_polygons(geometry.intersection(mask))
        else:
            parts = []
        clipped += [(part, es) for part in parts]
    return clipped

def shrink_and_expand(polygons, distance, min_area):
    '''
    Takes a list of (geometry, ES), a distance and a minimum area as inputs.
    Removes narrow parts of the polygons (negative and positive buffer) and polygons smaller than the minimum area.
    '''
    buffers = [geometry.buffer(-distance, 5).buffer(distance, 5) for geometry, _ in polygons]
    buffers = [geometry for geometry in buffers if not geometry.isEmpty()]
    if not buffers:
        return []
    return [(geometry, es) for geometry, es in clip(polygons, QgsGeometry.unaryUnion(buffers))
            if geometry.area() >= min_area]

def classify_part(vhm_ds, mask_path, part_id, limits, window_size_sh1, weighting_sh1, window_size_all, shrink_distance,
                  sieve_threshold):
    '''
    Takes an open VHM, the path to the mask features, the id of a perimeter part and the settings as inputs.
    Returns the raw stands (raster outlines) of this part as list of (geometry, ES).
    '''
    classes, geotransform = cut_and_reclassify_vhm(vhm_ds, mask_path, part_id, limits)

    # Focal statistics SH1 (only Ju+SH1), then twice over all classes
    classes = focal(classes, window_size_sh1, 'SH1', weighting_sh1)
    classes = focal(classes, window_size_all, 'majority')
    classes = focal(classes, window_size_all, 'majority')

    # Remove narrow and small areas and fill them with their surroundings
    polygons = array_to_polygons(classes, geotransform, skip_zero=True)
    polygons = shrink_and_expand(polygons, shrink_distance, 100)
    classes = polygons_to_array(polygons, classes.shape, geotransform)
    classes = focal(classes, window_size_all, 'expand')
    classes = sieve(classes, sieve_threshold)

    return array_to_polygons(classes, geotransform, skip_zero=False)

def shift_parts(stands):
    '''
    Takes the stands per perimeter part (list of lists) as input.
    Returns for each part a shift in x, so that the parts lie next to each other without touching. A tool can then process
    all parts in one call (much faster than one call per part) without mixing the stands of neighboring parts.
    '''
    shifts = []
    x_next = None
    for polygons in stands:
        if not polygons:
            shifts.append(0)
            continue
        x_min = min(geometry.boundingBox().xMinimum() for geometry, _ in polygons)
        x_max = max(geometry.boundingBox().xMaximum() for geometry, _ in polygons)
        shift = 0 if x_next is None else int(x_next - x_min)
        shifts.append(shift)
        x_next = x_max + shift + PART_GAP
    return shifts

def stands_to_layer(stands, shifts, crs):
    '''Takes the stands per perimeter part, their shifts and a CRS as inputs. Returns a memory layer with the fields ES and part.'''
    layer = QgsVectorLayer('Polygon?field=ES:integer&field=part:integer', 'stands', 'memory')
    layer.setCrs(crs)
    features = []
    for part, (polygons, shift) in enumerate(zip(stands, shifts)):
        for geometry, es in polygons:
            feature = QgsFeature(layer.fields())
            geometry = QgsGeometry(geometry)
            geometry.translate(shift, 0)
            feature.setGeometry(geometry)
            feature.setAttributes([es, part])
            features.append(feature)
    layer.dataProvider().addFeatures(features)
    return layer

def layer_to_stands(layer, shifts):
    '''Reverse of stands_to_layer.'''
    stands = [[] for _ in shifts]
    for feature in layer.getFeatures():
        geometry = feature.geometry()
        geometry.translate(-shifts[feature['part']], 0)
        stands[feature['part']].append((geometry, feature['ES']))
    return stands

def save_layer(layer, path, format='GPKG'):
    '''Saves a layer as file.'''
    result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(),
                                                       getVectorSaveOptions(format, 'utf-8'))
    if result[0] != QgsVectorFileWriter.NoError:
        raise RuntimeError(f'Could not write {path}: {result[1]}')

def simplify_polygons(stands, simplify_threshold, crs, raw_path, simple_path, feedback):
    '''
    Takes the stands per perimeter part, a simplifying threshold, a CRS and paths for the input and output of GRASS as inputs.
    Simplifies the geometry of all stands.
    '''
    shifts = shift_parts(stands)
    save_layer(stands_to_layer(stands, shifts, crs), raw_path)
    run_grass_algorithm("v.generalize", {'input': raw_path,'type':[0,1,2],'method':0,'threshold':simplify_threshold,'look_ahead':7,
        'reduction':50,'slide':0.5,'angle_thresh':3,'degree_thresh':0,'closeness_thresh':0,'betweeness_thresh':0,
        'alpha':1,'beta':1,'iterations':1,'-t':False,'-l':True,'output':simple_path,
        'error':'TEMPORARY_OUTPUT','GRASS_REGION_PARAMETER':None,'GRASS_SNAP_TOLERANCE_PARAMETER':-1,
        'GRASS_MIN_AREA_PARAMETER':0.0001,'GRASS_OUTPUT_TYPE_PARAMETER':0,'GRASS_VECTOR_DSCO':'',
        'GRASS_VECTOR_LCO':'','GRASS_VECTOR_EXPORT_NOCAT':False}, feedback=feedback, is_child_algorithm=True)
    return layer_to_stands(QgsVectorLayer(simple_path), shifts)

def clip_to_perimeter(polygons, perimeter):
    '''Takes a list of (geometry, ES) and the geometry of their perimeter part as inputs. Returns the single polygons within the perimeter.'''
    # Buffer to remove small errors
    return clip([(geometry.buffer(1e-05, 5), es) for geometry, es in polygons], perimeter)

def eliminate_small_polygons(stands, min_area_polygons, crs):
    '''
    Takes the stands per perimeter part, a minimum area and a CRS as inputs.
    Merges all stands smaller than minimum area with the neighbor with the longest common border.
    '''
    shifts = shift_parts(stands)
    layer = stands_to_layer(stands, shifts, crs)
    layer.selectByIds([f.id() for f in layer.getFeatures() if f.geometry().area() < min_area_polygons])
    result = processing.run("qgis:eliminateselectedpolygons", {'INPUT': layer, 'MODE': 2, 'OUTPUT': 'TEMPORARY_OUTPUT'})
    return layer_to_stands(result['OUTPUT'], shifts)

def merge_small_polygons(polygons, min_area_polygons):
    '''
    Takes the stands of a perimeter part (list of (geometry, ES)) and a minimum area as inputs.
    Merges all stands smaller than minimum area with the neighbor with the most similar development stage (the largest if several).
    '''
    geometries = {i: geometry for i, (geometry, _) in enumerate(polygons)}
    es = {i: es for i, (_, es) in enumerate(polygons)}
    areas = {i: geometry.area() for i, geometry in geometries.items()}

    isolated = set()  # small stands without neighbors stay as they are
    while True:
        id_small = next((i for i in areas if areas[i] < min_area_polygons and i not in isolated), None)
        if id_small is None:
            break
        geometry = geometries[id_small]
        box = geometry.boundingBox()
        neighbors = [i for i in geometries if i != id_small and geometries[i].boundingBox().intersects(box)
                     and not geometries[i].disjoint(geometry)]
        if not neighbors:
            isolated.add(id_small)
            continue

        # Neighbors without development stage (ES = 0, no data) last
        diff_es = {i: abs((es[i] if es[i] != 0 else 99) - es[id_small]) for i in neighbors}
        ranking = [1, 2, 3, 4, 5, 6, 0] + list(range(93, 100))
        best_rank = min(ranking.index(diff) for diff in diff_es.values())
        candidates = [i for i in neighbors if ranking.index(diff_es[i]) == best_rank]
        id_best = candidates[np.argmax([areas[i] for i in candidates])]

        geometries[id_best] = geometries[id_best].combine(geometry)
        areas[id_best] = geometries[id_best].area()
        del geometries[id_small], areas[id_small]

    return [(geometries[i], es[i]) for i in geometries]
