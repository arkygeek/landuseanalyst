"""Run the Landuse Analyst Processing algorithms directly (no Processing framework init)."""

import os

import numpy as np
import pytest
from osgeo import gdal

SETTLEMENT_X, SETTLEMENT_Y = 744800.0, 3611100.0


def _pointsLayer(thePoints, theSizes=None):
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

    myLayer = QgsVectorLayer("Point?crs=EPSG:32636&field=size_ha:double", "sites", "memory")
    myFeatures = []
    for myIndex, (x, y) in enumerate(thePoints):
        myFeature = QgsFeature(myLayer.fields())
        myFeature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        myFeature.setAttributes([float(theSizes[myIndex]) if theSizes else 1.0])
        myFeatures.append(myFeature)
    myLayer.dataProvider().addFeatures(myFeatures)
    return myLayer


def _run(theAlgorithm, theParameters):
    from qgis.core import QgsProcessingContext, QgsProcessingFeedback, QgsProject

    theAlgorithm.initAlgorithm({})
    myContext = QgsProcessingContext()
    myContext.setProject(QgsProject.instance())
    myFeedback = QgsProcessingFeedback()
    myResults, myOk = theAlgorithm.run(theParameters, myContext, myFeedback)
    assert myOk, myFeedback.textLog()
    return myResults, myContext


@pytest.mark.usefixtures("qtApp")
def test_provider_lists_three_algorithms():
    from la.processing.algorithms import allAlgorithms

    myNames = sorted(a.name() for a in allAlgorithms())
    assert myNames == [
        "agenticsimulation",
        "catchment",
        "microinfrastructure",
        "patchworkparcels",
        "thiessen",
        "walkingroutes",
        "xtent",
    ]


@pytest.mark.usefixtures("qtApp")
def test_thiessen_territories_cover_the_extent():
    from qgis.core import QgsProject
    from la.processing.lathiessenalgorithm import LaThiessenAlgorithm

    myPoints = [(0.0, 0.0), (1000.0, 0.0), (0.0, 1000.0), (1000.0, 1000.0), (500.0, 500.0)]
    myLayer = _pointsLayer(myPoints)
    QgsProject.instance().addMapLayer(myLayer)
    try:
        myResults, myContext = _run(LaThiessenAlgorithm(), {
            "SITES": myLayer.id(), "EXTENT": "-500,1500,-500,1500 [EPSG:32636]", "OUTPUT": "memory:"})
        myOutput = myContext.getMapLayer(myResults["OUTPUT"])
        assert myOutput.featureCount() == 5
        assert sum(f["area_ha"] for f in myOutput.getFeatures()) == pytest.approx(400.0, rel=1e-3)   # 2000 m square
        assert {f["site_fid"] for f in myOutput.getFeatures()} == {f.id() for f in myLayer.getFeatures()}
    finally:
        QgsProject.instance().removeMapLayer(myLayer.id())


@pytest.mark.usefixtures("qtApp")
def test_xtent_large_site_absorbs_small_neighbour(tmp_path):
    from qgis.core import QgsProject
    from la.processing.laxtentalgorithm import LaXtentAlgorithm

    myLayer = _pointsLayer([(0.0, 0.0), (600.0, 0.0)], theSizes=[100.0, 1.0])
    QgsProject.instance().addMapLayer(myLayer)
    try:
        myLabels = str(tmp_path / "labels.tif")
        myResults, myContext = _run(LaXtentAlgorithm(), {
            "SITES": myLayer.id(), "SIZE_FIELD": "size_ha", "EXTENT": "-2000,2600,-2000,2000 [EPSG:32636]",
            "SIZE_EXPONENT": 0.5, "DISTANCE_DECAY": 0.001, "RESOLUTION": 100,
            "OUTPUT": "memory:", "LABELS": myLabels})
        myOutput = myContext.getMapLayer(myResults["OUTPUT"])
        mySites = {f["site_fid"] for f in myOutput.getFeatures()}
        myBig = next(f.id() for f in myLayer.getFeatures() if f["size_ha"] == 100.0)
        assert mySites == {myBig}                       # the 1 Ha site is dominated
        assert os.path.exists(myLabels)
        myGrid = gdal.Open(myLabels).ReadAsArray()
        assert set(np.unique(myGrid)) <= {-1, 0}
    finally:
        QgsProject.instance().removeMapLayer(myLayer.id())


@pytest.mark.usefixtures("qtApp")
def test_walking_routes_on_the_shuna_window(tmp_path, shunaDemPath):
    pytest.importorskip("scipy")
    from qgis.core import QgsProject, QgsRasterLayer
    from la.processing.lawalkingroutesalgorithm import LaWalkingRoutesAlgorithm

    myDemPath = str(tmp_path / "dem.tif")
    myDs = gdal.Open(shunaDemPath); gt = myDs.GetGeoTransform()
    myCol = int((SETTLEMENT_X - gt[0]) / gt[1]) - 100; myRow = int((SETTLEMENT_Y - gt[3]) / gt[5]) - 100
    gdal.Translate(myDemPath, myDs, srcWin=[myCol, myRow, 200, 200], format="GTiff", outputType=gdal.GDT_Float32)
    myDs = None
    myDem = QgsRasterLayer(myDemPath, "dem")
    mySites = _pointsLayer([(SETTLEMENT_X, SETTLEMENT_Y), (SETTLEMENT_X + 1500, SETTLEMENT_Y + 300),
                            (SETTLEMENT_X - 900, SETTLEMENT_Y - 1200), (SETTLEMENT_X + 400, SETTLEMENT_Y - 1600)])
    QgsProject.instance().addMapLayer(myDem); QgsProject.instance().addMapLayer(mySites)
    try:
        myAccumulation = str(tmp_path / "usage.tif")
        myResults, myContext = _run(LaWalkingRoutesAlgorithm(), {
            "DEM": myDem.id(), "SITES": mySites.id(), "BUFFER_M": 500.0, "WAYPOINT": 2.0,
            "ROUTES": "memory:", "ACCUMULATION": myAccumulation})
        myRoutes = myContext.getMapLayer(myResults["ROUTES"])
        assert myRoutes.featureCount() >= 6                     # 3+ Delaunay edges, both directions
        for myFeature in myRoutes.getFeatures():
            assert myFeature["cost_s"] > 0 and myFeature["cost_h"] == pytest.approx(myFeature["cost_s"] / 3600.0)
            assert myFeature.geometry().length() > 500
        assert os.path.exists(myAccumulation)
        assert gdal.Open(myAccumulation).ReadAsArray().max() >= 2
    finally:
        QgsProject.instance().removeMapLayer(myDem.id()); QgsProject.instance().removeMapLayer(mySites.id())


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_catchment_algorithm_runs_a_thesis_scenario_headless(tmp_path, shunaDemPath, repoRoot):
    pytest.importorskip("scipy")
    from qgis.core import QgsProject, QgsRasterLayer
    from la.processing.lacatchmentalgorithm import LaCatchmentAlgorithm

    myDemPath = str(tmp_path / "dem.tif")
    myDs = gdal.Open(shunaDemPath); gt = myDs.GetGeoTransform()
    myCol = int((SETTLEMENT_X - gt[0]) / gt[1]) - 100; myRow = int((SETTLEMENT_Y - gt[3]) / gt[5]) - 100
    gdal.Translate(myDemPath, myDs, srcWin=[myCol, myRow, 200, 200], format="GTiff", outputType=gdal.GDT_Float32)
    myDs = None
    # low-ground suitability shared by crops and grazing
    mySuitPath = str(tmp_path / "suit.tif")
    myDem = gdal.Open(myDemPath); myElev = myDem.GetRasterBand(1).ReadAsArray()
    myOut = gdal.GetDriverByName("GTiff").Create(mySuitPath, 200, 200, 1, gdal.GDT_Byte)
    myOut.SetGeoTransform(myDem.GetGeoTransform()); myOut.SetProjection(myDem.GetProjection())
    myOut.GetRasterBand(1).WriteArray(((myElev >= -100) & (myElev <= 100)).astype(np.uint8)); myOut = None; myDem = None

    myDemLayer = QgsRasterLayer(myDemPath, "dem"); mySuitLayer = QgsRasterLayer(mySuitPath, "suit")
    QgsProject.instance().addMapLayer(myDemLayer); QgsProject.instance().addMapLayer(mySuitLayer)
    try:
        myFolder = str(tmp_path / "masks")
        myResults, _ = _run(LaCatchmentAlgorithm(), {
            "INPUT_DEM": myDemLayer.id(),
            "INPUT_SETTLEMENT": f"{SETTLEMENT_X},{SETTLEMENT_Y} [EPSG:32636]",
            "INPUT_PROFILE": os.path.join(repoRoot, "la", "scenarios", "thesis", "shuna_chalcolithic_s01.lascenario.json"),
            "INPUT_COMMON_CROP": mySuitLayer.id(), "INPUT_COMMON_GRAZING": mySuitLayer.id(),
            "APPLY_SLOPE": False, "SPLIT_FALLOW": False, "WINDOW_PIXELS": 200,
            "OUTPUT_COST": str(tmp_path / "cost.tif"), "OUTPUT_FOLDER": myFolder})
        assert os.path.exists(myResults["OUTPUT_COST"])
        myMasks = [f for f in os.listdir(myFolder) if f.endswith(".tif")]
        # S01's crops share the common land; its animals use dedicated grazing without a
        # raster and are reported as skipped, so only the common-crop mask is expected.
        assert any(f.startswith("commonCrop") for f in myMasks)
    finally:
        QgsProject.instance().removeMapLayer(myDemLayer.id()); QgsProject.instance().removeMapLayer(mySuitLayer.id())


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_patchwork_parcels_on_shuna_window(tmp_path, shunaDemPath, repoRoot):
    pytest.importorskip("scipy")
    from qgis.core import QgsProject, QgsRasterLayer
    from la.processing.lapatchworkalgorithm import LaPatchworkParcelsAlgorithm

    myDemPath = str(tmp_path / "dem.tif")
    myDs = gdal.Open(shunaDemPath)
    myGt = myDs.GetGeoTransform()
    myCol = int((SETTLEMENT_X - myGt[0]) / myGt[1]) - 75
    myRow = int((SETTLEMENT_Y - myGt[3]) / myGt[5]) - 75
    gdal.Translate(myDemPath, myDs, srcWin=[myCol, myRow, 150, 150], format="GTiff", outputType=gdal.GDT_Float32)
    myDs = None

    mySuitPath = str(tmp_path / "crop_mask.tif")
    myDem = gdal.Open(myDemPath)
    myElev = myDem.GetRasterBand(1).ReadAsArray()
    myOut = gdal.GetDriverByName("GTiff").Create(mySuitPath, 150, 150, 1, gdal.GDT_Byte)
    myOut.SetGeoTransform(myDem.GetGeoTransform())
    myOut.SetProjection(myDem.GetProjection())
    myOut.GetRasterBand(1).WriteArray((np.isfinite(myElev) & (myElev <= -100)).astype(np.uint8))
    myOut = None
    myDem = None

    myDemLayer = QgsRasterLayer(myDemPath, "dem")
    myCropLayer = QgsRasterLayer(mySuitPath, "crop_mask")
    QgsProject.instance().addMapLayer(myDemLayer)
    QgsProject.instance().addMapLayer(myCropLayer)
    try:
        myStatesPath = str(tmp_path / "states.tif")
        myScenarioPath = os.path.join(repoRoot, "la", "scenarios", "thesis", "shuna_chalcolithic_s01.lascenario.json")
        myScatRes, myScatCtx = _run(LaPatchworkParcelsAlgorithm(), {
            "INPUT_DEM": myDemLayer.id(),
            "INPUT_CROP_MASK": myCropLayer.id(),
            "INPUT_SETTLEMENT": f"{SETTLEMENT_X},{SETTLEMENT_Y} [EPSG:32636]",
            "INPUT_SCENARIO": myScenarioPath,
            "REGIME": 0,  # scattered
            "TARGET_PARCEL_HA": 0.75,
            "OUTPUT_PARCELS": "memory:",
            "OUTPUT_STATES": myStatesPath,
        })
        myLayer = myScatCtx.getMapLayer(myScatRes["OUTPUT_PARCELS"])
        assert myLayer.featureCount() == myScatRes["PARCEL_COUNT"] and myScatRes["PARCEL_COUNT"] > 10
        assert {f.name() for f in myLayer.fields()} >= {"parcel_id", "household_id", "tenure_tier", "state", "crop_name", "exposed_edge_m"}
        assert os.path.exists(myStatesPath)
        assert set(np.unique(gdal.Open(myStatesPath).ReadAsArray())) <= {0, 1, 2, 3}

        myBlkRes, _ = _run(LaPatchworkParcelsAlgorithm(), {
            "INPUT_DEM": myDemLayer.id(),
            "INPUT_CROP_MASK": myCropLayer.id(),
            "INPUT_SETTLEMENT": f"{SETTLEMENT_X},{SETTLEMENT_Y} [EPSG:32636]",
            "INPUT_SCENARIO": myScenarioPath,
            "REGIME": 2,  # block_fallow
            "TARGET_PARCEL_HA": 0.75,
            "OUTPUT_PARCELS": "memory:",
        })
        assert myBlkRes["TOTAL_VULNERABLE_EDGE_KM"] < myScatRes["TOTAL_VULNERABLE_EDGE_KM"]
    finally:
        QgsProject.instance().removeMapLayer(myDemLayer.id())
        QgsProject.instance().removeMapLayer(myCropLayer.id())


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_microinfrastructure_on_shuna_window(tmp_path, shunaDemPath, repoRoot):
    pytest.importorskip("scipy")
    from qgis.core import QgsProject, QgsRasterLayer
    from la.processing.lainfrastructurealgorithm import LaMicroInfrastructureAlgorithm

    myDemPath = str(tmp_path / "dem.tif")
    myDs = gdal.Open(shunaDemPath)
    myGt = myDs.GetGeoTransform()
    myCol = int((SETTLEMENT_X - myGt[0]) / myGt[1]) - 75
    myRow = int((SETTLEMENT_Y - myGt[3]) / myGt[5]) - 75
    gdal.Translate(myDemPath, myDs, srcWin=[myCol, myRow, 150, 150], format="GTiff", outputType=gdal.GDT_Float32)
    myDs = None

    mySuitPath = str(tmp_path / "crop_mask.tif")
    myDem = gdal.Open(myDemPath)
    myElev = myDem.GetRasterBand(1).ReadAsArray()
    myOut = gdal.GetDriverByName("GTiff").Create(mySuitPath, 150, 150, 1, gdal.GDT_Byte)
    myOut.SetGeoTransform(myDem.GetGeoTransform())
    myOut.SetProjection(myDem.GetProjection())
    myOut.GetRasterBand(1).WriteArray((np.isfinite(myElev) & (myElev <= -100)).astype(np.uint8))
    myOut = None
    myDem = None

    myDemLayer = QgsRasterLayer(myDemPath, "dem")
    myCropLayer = QgsRasterLayer(mySuitPath, "crop_mask")
    QgsProject.instance().addMapLayer(myDemLayer)
    QgsProject.instance().addMapLayer(myCropLayer)
    try:
        myTrafficPath = str(tmp_path / "traffic.tif")
        myScenarioPath = os.path.join(repoRoot, "la", "scenarios", "thesis", "shuna_chalcolithic_s01.lascenario.json")
        myRes, myCtx = _run(LaMicroInfrastructureAlgorithm(), {
            "INPUT_DEM": myDemLayer.id(),
            "INPUT_CROP_MASK": myCropLayer.id(),
            "INPUT_SETTLEMENT": f"{SETTLEMENT_X},{SETTLEMENT_Y} [EPSG:32636]",
            "INPUT_SCENARIO": myScenarioPath,
            "REGIME": 0,
            "TARGET_PARCEL_HA": 1.0,
            "OUTPUT_CANALS": "memory:",
            "OUTPUT_FOOTPATHS": "memory:",
            "OUTPUT_DROVEWAYS": "memory:",
            "OUTPUT_TRAFFIC": myTrafficPath,
        })
        myCanals = myCtx.getMapLayer(myRes["OUTPUT_CANALS"])
        myFootpaths = myCtx.getMapLayer(myRes["OUTPUT_FOOTPATHS"])
        myDroveways = myCtx.getMapLayer(myRes["OUTPUT_DROVEWAYS"])
        assert myCanals.featureCount() == myRes["CANAL_COUNT"] and myRes["CANAL_COUNT"] >= 1
        assert myFootpaths.featureCount() == myRes["FOOTPATH_COUNT"] and myRes["FOOTPATH_COUNT"] > 10
        assert myDroveways.featureCount() == myRes["DROVEWAY_COUNT"] and myRes["DROVEWAY_COUNT"] >= 3
        assert os.path.exists(myTrafficPath)
        assert int(gdal.Open(myTrafficPath).ReadAsArray().max()) >= 5
    finally:
        QgsProject.instance().removeMapLayer(myDemLayer.id())
        QgsProject.instance().removeMapLayer(myCropLayer.id())


@pytest.mark.usefixtures("qtApp")
def test_agentic_simulation_on_shuna_window(tmp_path, shunaDemPath):
    pytest.importorskip("scipy")
    from qgis.core import QgsProject, QgsRasterLayer
    from la.processing.lasimulationalgorithm import LaAgenticSimulationAlgorithm

    myDemPath = str(tmp_path / "dem.tif")
    myDs = gdal.Open(shunaDemPath)
    myGt = myDs.GetGeoTransform()
    myCol = int((SETTLEMENT_X - myGt[0]) / myGt[1]) - 75
    myRow = int((SETTLEMENT_Y - myGt[3]) / myGt[5]) - 75
    gdal.Translate(myDemPath, myDs, srcWin=[myCol, myRow, 150, 150], format="GTiff", outputType=gdal.GDT_Float32)
    myDs = None

    myArablePath = str(tmp_path / "arable.tif")
    myDem = gdal.Open(myDemPath)
    myElev = myDem.GetRasterBand(1).ReadAsArray()
    myOut = gdal.GetDriverByName("GTiff").Create(myArablePath, 150, 150, 1, gdal.GDT_Byte)
    myOut.SetGeoTransform(myDem.GetGeoTransform())
    myOut.SetProjection(myDem.GetProjection())
    myOut.GetRasterBand(1).WriteArray((np.isfinite(myElev) & (myElev <= -100)).astype(np.uint8))
    myOut = None
    myDem = None

    myDemLayer = QgsRasterLayer(myDemPath, "dem")
    myArableLayer = QgsRasterLayer(myArablePath, "arable")
    QgsProject.instance().addMapLayer(myDemLayer)
    QgsProject.instance().addMapLayer(myArableLayer)
    try:
        myCsvPath = str(tmp_path / "trajectory.csv")
        myRes, myCtx = _run(LaAgenticSimulationAlgorithm(), {
            "INPUT_DEM": myDemLayer.id(),
            "INPUT_ARABLE_MASK": myArableLayer.id(),
            "INPUT_SETTLEMENT": f"{SETTLEMENT_X},{SETTLEMENT_Y} [EPSG:32636]",
            "REGIME": 1,
            "YEARS": 45,
            "INITIAL_POP": 150,
            "ANNUAL_GROWTH_RATE": 0.03,
            "SATELLITE_RADIUS_KM": 0.70,
            "OUTPUT_FINAL_PARCELS": "memory:",
            "OUTPUT_HAMLETS": "memory:",
            "OUTPUT_TRAJECTORY_CSV": myCsvPath,
        })
        myParcels = myCtx.getMapLayer(myRes["OUTPUT_FINAL_PARCELS"])
        myHamlets = myCtx.getMapLayer(myRes["OUTPUT_HAMLETS"])
        assert myParcels.featureCount() > 100
        assert myHamlets.featureCount() >= 1
        assert myRes["FINAL_POP"] > 150
        assert os.path.exists(myCsvPath)
    finally:
        QgsProject.instance().removeMapLayer(myDemLayer.id())
        QgsProject.instance().removeMapLayer(myArableLayer.id())
