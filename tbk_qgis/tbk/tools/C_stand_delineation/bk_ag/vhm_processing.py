######################################################################
# Functions for VHM processing
# 07.12.2022
# (C) Raffael Bienz
######################################################################
import os.path
from osgeo import gdal
import numpy as np
from osgeo import osr
from qgis.core import (QgsRasterLayer)
import processing

def delete_raster(raster):
    '''Takes a raster as input and deletes it.'''
    data = gdal.Open(raster, gdal.GA_ReadOnly)
    driver = data.GetDriver()
    data = None
    if os.path.exists(raster):
        driver.Delete(raster)

def deleteRasterIfExists (raster_path):
    '''Takes a path to a raster file as input and deletes it, if it exists.'''
    if os.path.exists(raster_path):
        delete_raster(raster_path)

def reclassify_vhm(perimeter_dissolve, vhm_prefix, vhm_recl_prefix, reclass_table, vhm_clipped_path):
    '''Takes perimeter features, prefixes, a lookup table and a path as inputs.
        Reclassifies VHMs for each feature according to lookup table.
        Saves raster at path.
    '''
    for feature in perimeter_dissolve.getFeatures():
        id = feature['id']
        name_tile = vhm_prefix + str(id) + '.tif'
        name_tile_recl = vhm_recl_prefix + str(id) + '.tif'
        tile_recl_path = os.path.join(vhm_clipped_path, name_tile_recl)
        vhm_temp = QgsRasterLayer(os.path.join(vhm_clipped_path, name_tile))
        raster_reclass = processing.run("native:reclassifybytable",
            {'INPUT_RASTER':vhm_temp, 'TABLE':reclass_table, 'RASTER_BAND':1, 'DATA_TYPE':1, 'OUTPUT':'TEMPORARY_OUTPUT'})['OUTPUT']
        
        par = {'FIELD': 'id', 'INPUT': perimeter_dissolve, 'OPERATOR': 0, 'OUTPUT': 'TEMPORARY_OUTPUT', 'VALUE': id}
        mask = processing.run("qgis:extractbyattribute", par)

        # Buffer to remove edge effects
        mask_buf = processing.run("native:buffer", {'INPUT':mask['OUTPUT'],'DISTANCE':5,'SEGMENTS':5,'END_CAP_STYLE':0,
            'JOIN_STYLE':0,'MITER_LIMIT':2,'DISSOLVE':False,'OUTPUT':'TEMPORARY_OUTPUT'})

        par = {'INPUT': raster_reclass, 'MASK': mask_buf['OUTPUT'], 'NODATA': 0, 'ALPHA_BAND': False, 'CROP_TO_CUTLINE' : True, 'KEEP_RESOLUTION': False,
        'SET_RESOLUTION' : False, 'OPTIONS': '', 'DATA_TYPE': 1, 'OUTPUT': tile_recl_path}
        processing.run("gdal:cliprasterbymasklayer", par)['OUTPUT']

def cut_vhm_to_perimeter(perimeter_dissolve, vhm, vhm_prefix, vhm_clipped_path):
    '''Takes perimeter features, a VHM, prefixes and a path as inputs.
        Cuts VHM to features.
        Saves VHM at path.
    '''
    for feature in perimeter_dissolve.getFeatures():
        id = feature['id']
            
        par = {'FIELD': 'id', 'INPUT': perimeter_dissolve, 'OPERATOR': 0, 'OUTPUT': 'TEMPORARY_OUTPUT', 'VALUE': id}
        mask = processing.run("qgis:extractbyattribute", par)

        # Buffer to remove edge effects
        mask_buf = processing.run("native:buffer", {'INPUT':mask['OUTPUT'],'DISTANCE':5,'SEGMENTS':5,'END_CAP_STYLE':0,
            'JOIN_STYLE':0,'MITER_LIMIT':2,'DISSOLVE':False,'OUTPUT':'TEMPORARY_OUTPUT'})

        name_tile = vhm_prefix + str(id) + '.tif'
        par = {'INPUT': vhm, 'MASK': mask_buf['OUTPUT'], 'NODATA': None, 'ALPHA_BAND': True, 'CROP_TO_CUTLINE' : True, 'KEEP_RESOLUTION': False,
        'SET_RESOLUTION' : False, 'OPTIONS': '', 'DATA_TYPE': 0, 'OUTPUT': os.path.join(vhm_clipped_path, name_tile)}
        
        processing.run('gdal:cliprasterbymasklayer', par)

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

def focal(raster_layer, window_radius, method, weighting_sh1, output_path, set_no_data):
    '''Takes a raster, radius, method, weighting parameter and a path as inputs.
        Performs a focal statistics of the raster.
        Saves the raster to the path.
    '''
    # Load data as array
    ds = gdal.Open(raster_layer.dataProvider().dataSourceUri())
    vhm_arr = ds.GetRasterBand(1).ReadAsArray()

    # Get dimensions of raster
    n_rows, n_cols = vhm_arr.shape

    # Calculate new values for all cells
    if method=='majority':
        vhm_arr_new = np.where(vhm_arr == 0, 0, window_majority(vhm_arr, window_radius))

    elif method=='SH1':
        count_ju = window_counts(vhm_arr == 1, window_radius)
        count_sh1 = window_counts(vhm_arr == 2, window_radius)
        prop_sh1 = count_sh1 / np.maximum(count_ju + count_sh1, 1)
        is_ju_sh1 = (vhm_arr == 1) | (vhm_arr == 2)
        vhm_arr_new = np.where(is_ju_sh1, np.where(prop_sh1 >= weighting_sh1/100, 2, 1), vhm_arr)

    elif method=='expand':
        vhm_arr_new = np.where(vhm_arr == 0, window_majority(vhm_arr, window_radius), vhm_arr)

    else:
        raise ValueError(f'Method not defined: {method}')

    # Save as new raster
    geotransform = ds.GetGeoTransform()
    prj = ds.GetProjection()
    driver = gdal.GetDriverByName("GTiff")
    dst_ds = driver.Create(output_path, n_cols, n_rows, 1, 1)

    dst_ds.GetRasterBand(1).WriteArray(vhm_arr_new)
    if set_no_data:
        dst_ds.GetRasterBand(1).SetNoDataValue(0)
    dst_ds.SetGeoTransform(geotransform)
    srs = osr.SpatialReference(wkt = prj)
    dst_ds.SetProjection( srs.ExportToWkt())
    dst_ds = None
    ds = None
    
def focal_folder (perimeter_dissolve, window_size, method, weighting_sh1, source_path, source_prefix, dest_path, dest_prefix, set_no_data):
    '''
    Takes perimeter features, prefixes, a window size, a method, weighting parameter, no data value and paths as inputs. 
    Performs focal statistics for all rasters at a given path.
    Saves the rasters to the output path.
    '''
    window_radius = round(window_size/2-0.1)

    for feature in perimeter_dissolve.getFeatures():
        id = feature['id']
        name_tile_source = source_prefix + str(id) + '.tif'
        vhm_temp = QgsRasterLayer(os.path.join(source_path, name_tile_source))

        name_tile_focal = dest_prefix + str(id) + '.tif'
        tile_focal_path = os.path.join(dest_path, name_tile_focal)

        focal(vhm_temp, window_radius, method, weighting_sh1, tile_focal_path, set_no_data)

def sieve_vhm(perimeter_dissolve, source_path, source_prefix, dest_path, dest_prefix, sieve_thresh):
    '''
    Takes perimeter features, prefixes, a sieving threshold and paths as inputs. 
    Combines areas under the threshold with neighbors.
    Saves the rasters to the output path.
    '''
    for feature in perimeter_dissolve.getFeatures():
        id = feature['id']
        name_tile_source = source_prefix + str(id) + '.tif'
        vhm_temp = QgsRasterLayer(os.path.join(source_path, name_tile_source))

        name_tile_out = dest_prefix + str(id) + '.tif'
        tile_out_path = os.path.join(dest_path, name_tile_out)
        processing.run("gdal:sieve", {'INPUT': vhm_temp,'THRESHOLD':sieve_thresh,'EIGHT_CONNECTEDNESS':False,'NO_MASK':False,'MASK_LAYER':None,'EXTRA':'','OUTPUT':tile_out_path})

def vhm_to_polygon(perimeter_dissolve, source_prefix, dest_prefix, vhm_clipped_path, out_path):
    '''
    Takes perimeter features, prefixes, a sieving threshold and paths as inputs. 
    Converts a raster dataset to a polygon dataset.
    Saves the features as gpkg.
    '''
    for feature in perimeter_dissolve.getFeatures():
        id = feature['id']
        name_tile_source = source_prefix + str(id) + '.tif'
        vhm_temp = QgsRasterLayer(os.path.join(vhm_clipped_path, name_tile_source))

        name_gpkg = dest_prefix + str(id) + '.gpkg'
        path_output = os.path.join(out_path, name_gpkg)

        processing.run('gdal:polygonize', {'INPUT': vhm_temp, 'BAND':1, 'FIELD':"ES", 'OUTPUT':path_output})

