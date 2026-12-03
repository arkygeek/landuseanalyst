"""Offscreen tests for Stage 2–4 QGIS layer styling, Processing post-processors, and dock wiring."""

import os

import numpy as np
import pytest
from osgeo import gdal

SETTLEMENT_X = 744800.0
SETTLEMENT_Y = 3611100.0


def _windowShunaDem(theSource: str, theOut: str, theHalfSize: int = 75) -> None:
    myDs = gdal.Open(theSource)
    myGt = myDs.GetGeoTransform()
    myCol = int((SETTLEMENT_X - myGt[0]) / myGt[1]) - theHalfSize
    myRow = int((SETTLEMENT_Y - myGt[3]) / myGt[5]) - theHalfSize
    mySize = theHalfSize * 2
    gdal.Translate(
        theOut,
        myDs,
        srcWin=[myCol, myRow, mySize, mySize],
        format="GTiff",
        outputType=gdal.GDT_Float32,
    )
    myDs = None


def _writeLowGroundMask(theDemPath: str, theOutPath: str) -> None:
    myDem = gdal.Open(theDemPath)
    myElev = myDem.GetRasterBand(1).ReadAsArray()
    myMask = (np.isfinite(myElev) & (myElev <= -100.0)).astype(np.uint8)
    myOut = gdal.GetDriverByName("GTiff").Create(
        theOutPath, myDem.RasterXSize, myDem.RasterYSize, 1, gdal.GDT_Byte
    )
    myOut.SetGeoTransform(myDem.GetGeoTransform())
    myOut.SetProjection(myDem.GetProjection())
    myOut.GetRasterBand(1).WriteArray(myMask)
    myOut.FlushCache()
    myOut = None
    myDem = None


@pytest.mark.usefixtures("qtApp")
def test_patchwork_parcel_style_modes():
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
    from la.gui.lalayerstyles import LaLayerStyles

    myUri = (
        "MultiPolygon?crs=EPSG:32636"
        "&field=parcel_id:integer"
        "&field=state:string"
        "&field=tenure_tier:string"
        "&field=exposed_edge_m:double"
        "&field=soil_n_kg_ha:double"
    )
    myLayer = QgsVectorLayer(myUri, "parcels_test", "memory")
    assert myLayer.isValid()
    myRing = [
        QgsPointXY(0.0, 0.0),
        QgsPointXY(50.0, 0.0),
        QgsPointXY(50.0, 50.0),
        QgsPointXY(0.0, 50.0),
        QgsPointXY(0.0, 0.0),
    ]
    myFeat = QgsFeature(myLayer.fields())
    myGeom = QgsGeometry.fromPolygonXY([myRing])
    myGeom.convertToMultiType()
    myFeat.setGeometry(myGeom)
    myFeat.setAttributes([1, "sown", "core_elite", 120.0, 62.5])
    myLayer.dataProvider().addFeatures([myFeat])

    assert LaLayerStyles.applyPatchworkParcelsStyle(myLayer, "state") is True
    assert myLayer.renderer().type() == "categorizedSymbol"
    assert len(myLayer.renderer().categories()) >= 4

    assert LaLayerStyles.applyPatchworkParcelsStyle(myLayer, "soil_n") is True
    assert myLayer.renderer().type() == "graduatedSymbol"
    assert len(myLayer.renderer().ranges()) == 5

    assert LaLayerStyles.applyPatchworkParcelsStyle(myLayer, "exposed_edge") is True
    assert myLayer.renderer().type() == "graduatedSymbol"
    assert len(myLayer.renderer().ranges()) == 4

    assert LaLayerStyles.applyPatchworkParcelsStyle(myLayer, "tenure_tier") is True
    assert myLayer.renderer().type() == "categorizedSymbol"

    assert LaLayerStyles.applyPatchworkParcelsStyle(myLayer, "unknown_mode") is False

    # Missing field returns False gracefully without overwriting the current renderer
    myBare = QgsVectorLayer("MultiPolygon?crs=EPSG:32636&field=state:string", "bare", "memory")
    assert LaLayerStyles.applyPatchworkParcelsStyle(myBare, "soil_n") is False


@pytest.mark.usefixtures("qtApp")
def test_infrastructure_and_hamlet_styles():
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
    from la.gui.lalayerstyles import LaLayerStyles

    myCanals = QgsVectorLayer("LineString?crs=EPSG:32636&field=canal_id:integer", "canals", "memory")
    LaLayerStyles.applyCanalsStyle(myCanals)
    assert myCanals.renderer().type() == "singleSymbol"

    myFootpaths = QgsVectorLayer(
        "LineString?crs=EPSG:32636&field=erosion_risk:string", "footpaths", "memory"
    )
    LaLayerStyles.applyFootpathsStyle(myFootpaths)
    assert myFootpaths.renderer().type() == "categorizedSymbol"
    assert myFootpaths.renderer().classAttribute() == "erosion_risk"
    assert len(myFootpaths.renderer().categories()) == 3

    myDroveways = QgsVectorLayer("LineString?crs=EPSG:32636&field=drove_id:integer", "droves", "memory")
    LaLayerStyles.applyDrovewaysStyle(myDroveways)
    assert myDroveways.renderer().type() == "singleSymbol"

    myHamlets = QgsVectorLayer(
        "Point?crs=EPSG:32636&field=hamlet_id:integer&field=founded_yr:integer&field=active:integer",
        "hamlets",
        "memory",
    )
    myFeat = QgsFeature(myHamlets.fields())
    myFeat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(744900.0, 3611200.0)))
    myFeat.setAttributes([1, 18, 1])
    myHamlets.dataProvider().addFeatures([myFeat])
    LaLayerStyles.applyHamletsStyle(myHamlets)
    assert myHamlets.renderer().type() == "categorizedSymbol"
    assert myHamlets.renderer().classAttribute() == "active"
    assert myHamlets.labelsEnabled() is True


@pytest.mark.usefixtures("qtApp")
def test_raster_styles_state_and_traffic(tmp_path):
    from qgis.core import QgsRasterLayer
    from la.gui.lalayerstyles import LaLayerStyles

    myStatePath = str(tmp_path / "states.tif")
    myTrafficPath = str(tmp_path / "traffic.tif")
    myDriver = gdal.GetDriverByName("GTiff")

    myDsState = myDriver.Create(myStatePath, 10, 10, 1, gdal.GDT_Byte)
    myDsState.SetGeoTransform((0.0, 10.0, 0.0, 100.0, 0.0, -10.0))
    myStateArr = np.zeros((10, 10), dtype=np.uint8)
    myStateArr[1:4, 1:4] = 1
    myStateArr[4:7, 4:7] = 2
    myStateArr[7:9, 7:9] = 3
    myDsState.GetRasterBand(1).WriteArray(myStateArr)
    myDsState.FlushCache()
    myDsState = None

    myDsTraffic = myDriver.Create(myTrafficPath, 10, 10, 1, gdal.GDT_Int32)
    myDsTraffic.SetGeoTransform((0.0, 10.0, 0.0, 100.0, 0.0, -10.0))
    myTrafficArr = np.zeros((10, 10), dtype=np.int32)
    myTrafficArr[2, 2:8] = 12
    myDsTraffic.GetRasterBand(1).WriteArray(myTrafficArr)
    myDsTraffic.FlushCache()
    myDsTraffic = None

    myStateLayer = QgsRasterLayer(myStatePath, "states")
    assert myStateLayer.isValid()
    LaLayerStyles.applyCropStateRasterStyle(myStateLayer)
    assert myStateLayer.renderer().type() == "paletted"

    myTrafficLayer = QgsRasterLayer(myTrafficPath, "traffic")
    assert myTrafficLayer.isValid()
    LaLayerStyles.applyTrafficDensityStyle(myTrafficLayer)
    assert myTrafficLayer.renderer().type() == "singlebandpseudocolor"
    myItems = myTrafficLayer.renderer().shader().rasterShaderFunction().colorRampItemList()
    assert myItems[0].value == 0.0 and myItems[0].color.alpha() == 0
    assert myTrafficLayer.opacity() == pytest.approx(0.75)


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_processing_algorithms_attach_style_postprocessors(tmp_path, shunaDemPath):
    pytest.importorskip("scipy")
    from qgis.core import QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsRasterLayer
    from la.lib.lautils import LaUtils
    from la.processing.lainfrastructurealgorithm import LaMicroInfrastructureAlgorithm
    from la.processing.lapatchworkalgorithm import LaPatchworkParcelsAlgorithm
    from la.processing.lasimulationalgorithm import LaAgenticSimulationAlgorithm
    from la.processing.lastylepostprocessor import LaStylePostProcessor

    myDemPath = str(tmp_path / "dem.tif")
    myMaskPath = str(tmp_path / "mask.tif")
    _windowShunaDem(shunaDemPath, myDemPath)
    _writeLowGroundMask(myDemPath, myMaskPath)

    myProject = QgsProject.instance()
    myProject.clear()
    myDemLayer = QgsRasterLayer(myDemPath, "dem")
    myMaskLayer = QgsRasterLayer(myMaskPath, "mask")
    myProject.addMapLayer(myDemLayer)
    myProject.addMapLayer(myMaskLayer)

    try:
        # 1. Stage 2: patchwork parcels + crop state raster
        myParcelsGpkg = str(tmp_path / "parcels_out.gpkg")
        myStatesOut = str(tmp_path / "states_out.tif")
        myAlg2 = LaPatchworkParcelsAlgorithm()
        myAlg2.initAlgorithm({})
        myCtx2 = QgsProcessingContext()
        myCtx2.setProject(myProject)
        myCtx2.addLayerToLoadOnCompletion(
            myParcelsGpkg, QgsProcessingContext.LayerDetails("Parcels", myProject, "OUTPUT_PARCELS")
        )
        myCtx2.addLayerToLoadOnCompletion(
            myStatesOut, QgsProcessingContext.LayerDetails("States", myProject, "OUTPUT_STATES")
        )
        myRes2, myOk2 = myAlg2.run(
            {
                "INPUT_DEM": myDemLayer.id(),
                "INPUT_CROP_MASK": myMaskLayer.id(),
                "INPUT_SETTLEMENT": f"{SETTLEMENT_X},{SETTLEMENT_Y} [EPSG:32636]",
                "REGIME": 0,
                "TARGET_PARCEL_HA": 1.0,
                "OUTPUT_PARCELS": myParcelsGpkg,
                "OUTPUT_STATES": myStatesOut,
            },
            myCtx2,
            QgsProcessingFeedback(),
        )
        assert myOk2
        from qgis.core import QgsVectorLayer
        myParcelDest = myRes2["OUTPUT_PARCELS"]
        myParcelProc = myCtx2.layerToLoadOnCompletionDetails(myParcelDest).postProcessor()
        assert isinstance(myParcelProc, LaStylePostProcessor)
        myParcelLayer = QgsVectorLayer(myParcelDest, "Parcels", "ogr")
        assert myParcelLayer.isValid()
        myParcelProc.postProcessLayer(myParcelLayer, myCtx2, QgsProcessingFeedback())
        assert myParcelLayer.renderer().type() == "categorizedSymbol"

        assert myRes2["OUTPUT_STATES"] == myStatesOut
        assert isinstance(
            myCtx2.layerToLoadOnCompletionDetails(myStatesOut).postProcessor(),
            LaStylePostProcessor,
        )
        myStateLayer = QgsRasterLayer(myStatesOut, "States")
        myCtx2.layerToLoadOnCompletionDetails(myStatesOut).postProcessor().postProcessLayer(
            myStateLayer, myCtx2, QgsProcessingFeedback()
        )
        assert myStateLayer.renderer().type() == "paletted"

        # 2. Stage 3: micro-infrastructure using file GPKG outputs (deterministic keys for completion)
        myCanalsGpkg = str(tmp_path / "canals.gpkg")
        myFootGpkg = str(tmp_path / "footpaths.gpkg")
        myDroveGpkg = str(tmp_path / "droveways.gpkg")
        myTrafficOut = str(tmp_path / "traffic_out.tif")
        myAlg3 = LaMicroInfrastructureAlgorithm()
        myAlg3.initAlgorithm({})
        myCtx3 = QgsProcessingContext()
        myCtx3.setProject(myProject)
        for myPath, myName, myParam in (
            (myCanalsGpkg, "Canals", "OUTPUT_CANALS"),
            (myFootGpkg, "Footpaths", "OUTPUT_FOOTPATHS"),
            (myDroveGpkg, "Droveways", "OUTPUT_DROVEWAYS"),
            (myTrafficOut, "Traffic", "OUTPUT_TRAFFIC"),
        ):
            myCtx3.addLayerToLoadOnCompletion(
                myPath, QgsProcessingContext.LayerDetails(myName, myProject, myParam)
            )
        myRes3, myOk3 = myAlg3.run(
            {
                "INPUT_DEM": myDemLayer.id(),
                "INPUT_CROP_MASK": myMaskLayer.id(),
                "INPUT_SETTLEMENT": f"{SETTLEMENT_X},{SETTLEMENT_Y} [EPSG:32636]",
                "TARGET_PARCEL_HA": 1.0,
                "OUTPUT_CANALS": myCanalsGpkg,
                "OUTPUT_FOOTPATHS": myFootGpkg,
                "OUTPUT_DROVEWAYS": myDroveGpkg,
                "OUTPUT_TRAFFIC": myTrafficOut,
            },
            myCtx3,
            QgsProcessingFeedback(),
        )
        assert myOk3
        for myDestKey, myLayerObj, myExpectedRenderer in (
            (myRes3["OUTPUT_CANALS"], None, "singleSymbol"),
            (myRes3["OUTPUT_FOOTPATHS"], None, "categorizedSymbol"),
            (myRes3["OUTPUT_DROVEWAYS"], None, "singleSymbol"),
            (myRes3["OUTPUT_TRAFFIC"], None, "singlebandpseudocolor"),
        ):
            myDetails = myCtx3.layerToLoadOnCompletionDetails(myDestKey)
            myProc = myDetails.postProcessor()
            assert isinstance(myProc, LaStylePostProcessor)
            if myDestKey.endswith(".tif"):
                myLayerObj = QgsRasterLayer(myDestKey, "traffic")
            else:
                from qgis.core import QgsVectorLayer
                myLayerObj = QgsVectorLayer(myDestKey, "vec", "ogr")
            assert myLayerObj.isValid()
            myProc.postProcessLayer(myLayerObj, myCtx3, QgsProcessingFeedback())
            assert myLayerObj.renderer().type() == myExpectedRenderer

        # 3. Stage 4: simulation file GPKG outputs
        mySimParcelsGpkg = str(tmp_path / "sim_parcels.gpkg")
        myHamletsGpkg = str(tmp_path / "hamlets.gpkg")
        myAlg4 = LaAgenticSimulationAlgorithm()
        myAlg4.initAlgorithm({})
        myCtx4 = QgsProcessingContext()
        myCtx4.setProject(myProject)
        myCtx4.addLayerToLoadOnCompletion(
            mySimParcelsGpkg, QgsProcessingContext.LayerDetails("Final Parcels", myProject, "OUTPUT_FINAL_PARCELS")
        )
        myCtx4.addLayerToLoadOnCompletion(
            myHamletsGpkg, QgsProcessingContext.LayerDetails("Hamlets", myProject, "OUTPUT_HAMLETS")
        )
        myRes4, myOk4 = myAlg4.run(
            {
                "INPUT_DEM": myDemLayer.id(),
                "INPUT_ARABLE_MASK": myMaskLayer.id(),
                "INPUT_SETTLEMENT": f"{SETTLEMENT_X},{SETTLEMENT_Y} [EPSG:32636]",
                "YEARS": 35,
                "INITIAL_POP": 150,
                "ANNUAL_GROWTH_RATE": 0.03,
                "SATELLITE_RADIUS_KM": 0.70,
                "OUTPUT_FINAL_PARCELS": mySimParcelsGpkg,
                "OUTPUT_HAMLETS": myHamletsGpkg,
            },
            myCtx4,
            QgsProcessingFeedback(),
        )
        assert myOk4
        from qgis.core import QgsVectorLayer
        for myDestKey, myExpectedRenderer in (
            (myRes4["OUTPUT_FINAL_PARCELS"], "categorizedSymbol"),
            (myRes4["OUTPUT_HAMLETS"], "categorizedSymbol"),
        ):
            myProc = myCtx4.layerToLoadOnCompletionDetails(myDestKey).postProcessor()
            assert isinstance(myProc, LaStylePostProcessor)
            myLayerObj = QgsVectorLayer(myDestKey, "vec", "ogr")
            assert myLayerObj.isValid()
            myProc.postProcessLayer(myLayerObj, myCtx4, QgsProcessingFeedback())
            assert myLayerObj.renderer().type() == myExpectedRenderer
    finally:
        LaUtils.clearRegistries()
        myProject.clear()


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_dock_landscape_buttons_add_styled_layers_to_canvas(tmp_path, shunaDemPath):
    pytest.importorskip("scipy")
    from qgis.PyQt.QtTest import QTest
    from qgis.core import QgsProject, QgsRasterLayer
    from la.gui.lalandscapetask import AGENTIC_GROUP_NAME
    from la.gui.laresultsdock import LaResultsDock
    from la.gui.lascenariocontroller import LaScenarioController
    from la.gui.lasettingsdock import LaSettingsDock
    from la.lib.lautils import LaUtils

    myDemPath = str(tmp_path / "shuna_win.tif")
    _windowShunaDem(shunaDemPath, myDemPath)

    myProject = QgsProject.instance()
    myProject.clear()
    myDemLayer = QgsRasterLayer(myDemPath, "Shuna Window DEM")
    assert myDemLayer.isValid()
    myProject.addMapLayer(myDemLayer)

    myController = LaScenarioController()
    mySettings = LaSettingsDock(myController, None)
    myResults = LaResultsDock(myController)
    try:
        myFinished = []
        myController.landscapeFinished.connect(lambda ok, msg, meta: myFinished.append((ok, msg, meta)))

        # Verify clean warning when no DEM is selected
        mySettings.catchmentPanel.cboDem.setAllowEmptyLayer(True)
        mySettings.catchmentPanel.cboDem.setLayer(None)
        myResults.pbnMapPatchwork.click()
        QTest.qWait(50)
        assert len(myFinished) == 1
        assert myFinished[0][0] is False
        assert "Select a DEM" in myFinished[0][1]
        myFinished.clear()

        # Select DEM + seed + all crops/animals and compute diet
        mySettings.catchmentPanel.cboDem.setLayer(myDemLayer)
        mySettings.catchmentPanel.setSeed(SETTLEMENT_X, SETTLEMENT_Y)
        mySettings.agriculturePanel.pbnSelectAll.click()
        QTest.qWait(250)
        mySettings.footer.pbnCalculate.click()
        assert myController.hasResults()

        def _waitForLandscape():
            for _ in range(300):
                QTest.qWait(50)
                if myFinished:
                    return myFinished.pop(0)
            pytest.fail("Landscape background task timed out")

        # Stage 2: Map Patchwork
        myResults.pbnMapPatchwork.click()
        myOk, myMsg, myMeta = _waitForLandscape()
        assert myOk, myMsg
        myGroup = myProject.layerTreeRoot().findGroup(AGENTIC_GROUP_NAME)
        assert myGroup is not None
        myParcelLayer2 = myProject.mapLayer(myMeta["parcelLayerId"])
        assert myParcelLayer2 is not None and myParcelLayer2.featureCount() >= 5
        assert myParcelLayer2.renderer().type() == "categorizedSymbol"

        # Switching style mode updates renderer or explains missing Stage 4 field cleanly
        myIdxEdge = myResults.cboParcelStyle.findData("exposed_edge")
        myResults.cboParcelStyle.setCurrentIndex(myIdxEdge)
        assert myParcelLayer2.renderer().type() == "graduatedSymbol"
        myIdxSoil = myResults.cboParcelStyle.findData("soil_n")
        myResults.cboParcelStyle.setCurrentIndex(myIdxSoil)
        assert "Stage 4" in myResults.lblLandscapeMapStatus.text()
        myResults.cboParcelStyle.setCurrentIndex(myResults.cboParcelStyle.findData("state"))

        # Stage 3: Canals, Footpaths & Droveways
        myResults.pbnMapInfrastructure.click()
        myOk3, myMsg3, myMeta3 = _waitForLandscape()
        assert myOk3, myMsg3
        myAddedNames = [myProject.mapLayer(lid).name() for lid in myMeta3["layerIds"]]
        assert "Irrigation canals" in myAddedNames
        assert "Farmer footpaths" in myAddedNames
        assert "Livestock droveways" in myAddedNames
        assert "Patchwork field parcels" in myAddedNames
        for myLid in myMeta3["layerIds"]:
            myLyr = myProject.mapLayer(myLid)
            assert myLyr.renderer() is not None

        # Stage 4: Run Multi-Year Simulation
        myResults.sbSimYears.setValue(40)
        myResults.sbSimRadiusKm.setValue(0.70)
        myResults.pbnRunSimulation.click()
        myOk4, myMsg4, myMeta4 = _waitForLandscape()
        assert myOk4, myMsg4
        myParcelLayer4 = myProject.mapLayer(myMeta4["parcelLayerId"])
        assert myParcelLayer4 is not None and myParcelLayer4.featureCount() >= 5
        assert myParcelLayer4.renderer().type() == "categorizedSymbol"

        # Now Soil N styling succeeds on the Stage 4 layer
        myResults.cboParcelStyle.setCurrentIndex(myIdxSoil)
        assert myParcelLayer4.renderer().type() == "graduatedSymbol"

        myHamlets = [
            myProject.mapLayer(lid)
            for lid in myMeta4["layerIds"]
            if myProject.mapLayer(lid).name() == "Satellite pastoral hamlets"
        ]
        assert len(myHamlets) == 1
        assert myHamlets[0].renderer().type() == "categorizedSymbol"
        assert myHamlets[0].labelsEnabled() is True
    finally:
        mySettings.close()
        myResults.close()
        LaUtils.clearRegistries()
        myProject.clear()
