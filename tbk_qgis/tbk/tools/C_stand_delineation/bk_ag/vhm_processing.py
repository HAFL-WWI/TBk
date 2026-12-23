######################################################################
# Functions for VHM processing
# 07.12.2022
# (C) Raffael Bienz
#
# All functions work in memory on the raster of one perimeter part (see classify_part in bk_processing.py)
######################################################################
from osgeo import gdal, ogr, osr
import numpy as np
from qgis.core import QgsGeometry

def cut_and_reclassify_vhm(vhm_ds, mask_path, part_id, limits):
    '''Takes an open VHM, the path to the mask features, the id of a feature and the upper height limits of the classes as inputs.
        Cuts the VHM to the feature and classifies it.
        Returns an array with the classes (1 = lowest, 0 = outside or no data) and the geotransform.
    '''
    ds = gdal.Warp('', vhm_ds, format='MEM', cutlineDSName=mask_path, cutlineWhere=f'id = {part_id}',
                   cropToCutline=True, dstAlpha=True)
    if ds is None:
        raise RuntimeError(f'The VHM could not be cut to perimeter part {part_id}: {gdal.GetLastErrorMsg()}')
    vhm_arr = ds.GetRasterBand(1).ReadAsArray()
    inside = (ds.GetRasterBand(ds.RasterCount).ReadAsArray() > 0) & np.isfinite(vhm_arr) & (vhm_arr > -99)
    classes = np.where(inside, np.digitize(vhm_arr, limits, right=True) + 1, 0).astype(np.uint8)
    return classes, ds.GetGeoTransform()

def window_counts(mask, window_radius):
    '''Takes a boolean array and a radius as inputs.
        Returns for each cell the number of True cells within the radius (rectangular, cut off at the array border).
    '''
    n_rows, n_cols = mask.shape
    # cumulative sums: the count in a window follows from its four corners
    sums = np.zeros((n_rows + 1, n_cols + 1), dtype=np.int64)
    sums[1:, 1:] = mask.cumsum(axis=0, dtype=np.int64).cumsum(axis=1)
    r_min = np.maximum(np.arange(n_rows) - window_radius, 0)
    r_max = np.minimum(np.arange(n_rows) + window_radius + 1, n_rows)
    c_min = np.maximum(np.arange(n_cols) - window_radius, 0)
    c_max = np.minimum(np.arange(n_cols) + window_radius + 1, n_cols)
    return (sums[np.ix_(r_max, c_max)] - sums[np.ix_(r_min, c_max)]
            - sums[np.ix_(r_max, c_min)] + sums[np.ix_(r_min, c_min)])

def window_majority(array, window_radius):
    '''Takes an array of classes and a radius as inputs.
        Returns for each cell the most frequent class within the radius (0 is ignored, lowest class if tied, 0 if there is none).
    '''
    best_class = np.zeros(array.shape, dtype=array.dtype)
    best_count = np.zeros(array.shape, dtype=np.int64)
    for value in np.unique(array[array != 0]):
        count = window_counts(array == value, window_radius)
        better = count > best_count
        best_class[better] = value
        best_count[better] = count[better]
    return best_class

def focal(array, window_size, method, weighting_sh1=0):
    '''Takes an array of classes, a window size, a method and a weighting parameter as inputs.
        Returns the focal statistics of the array.
    '''
    window_radius = round(window_size/2-0.1)

    if method=='majority':
        return np.where(array == 0, 0, window_majority(array, window_radius)).astype(np.uint8)

    elif method=='SH1':
        count_ju = window_counts(array == 1, window_radius)
        count_sh1 = window_counts(array == 2, window_radius)
        prop_sh1 = count_sh1 / np.maximum(count_ju + count_sh1, 1)
        is_ju_sh1 = (array == 1) | (array == 2)
        return np.where(is_ju_sh1, np.where(prop_sh1 >= weighting_sh1/100, 2, 1), array).astype(np.uint8)

    elif method=='expand':
        return np.where(array == 0, window_majority(array, window_radius), array).astype(np.uint8)

    raise ValueError(f'Method not defined: {method}')

def array_to_dataset(array, geotransform):
    '''Takes an array and a geotransform as inputs. Returns them as raster dataset in memory.'''
    ds = gdal.GetDriverByName('MEM').Create('', array.shape[1], array.shape[0], 1, gdal.GDT_Byte)
    ds.SetGeoTransform(geotransform)
    ds.GetRasterBand(1).WriteArray(array)
    return ds

def memory_layer():
    '''Returns an empty OGR polygon layer in memory with the field ES (and its data source, which has to be kept).'''
    ds = ogr.GetDriverByName('Memory').CreateDataSource('')
    layer = ds.CreateLayer('es', None, ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn('ES', ogr.OFTInteger))
    return ds, layer

def sieve(array, sieve_thresh):
    '''Takes an array of classes and a sieving threshold as inputs. Combines areas under the threshold with neighbors.'''
    ds = array_to_dataset(array, (0, 1, 0, 0, 0, -1))
    band = ds.GetRasterBand(1)
    gdal.SieveFilter(band, None, band, sieve_thresh, 4)
    return band.ReadAsArray()

def array_to_polygons(array, geotransform, skip_zero):
    '''Takes an array of classes and its geotransform as inputs. Returns its areas as list of (geometry, class).'''
    raster = array_to_dataset(array, geotransform)
    band = raster.GetRasterBand(1)
    ds, layer = memory_layer()
    gdal.Polygonize(band, band if skip_zero else None, layer, 0)
    polygons = []
    for feature in layer:
        geometry = QgsGeometry()
        geometry.fromWkb(bytes(feature.GetGeometryRef().ExportToWkb()))
        polygons.append((geometry, feature.GetField(0)))
    return polygons

def polygons_to_array(polygons, shape, geotransform):
    '''Takes a list of (geometry, class) and the shape and geotransform of an array as inputs. Returns the polygons as array.'''
    raster = array_to_dataset(np.zeros(shape, dtype=np.uint8), geotransform)
    ds, layer = memory_layer()
    for geometry, es in polygons:
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetField(0, es)
        feature.SetGeometry(ogr.CreateGeometryFromWkb(bytes(geometry.asWkb())))
        layer.CreateFeature(feature)
    gdal.RasterizeLayer(raster, [1], layer, options=['ATTRIBUTE=ES'])
    return raster.GetRasterBand(1).ReadAsArray()
