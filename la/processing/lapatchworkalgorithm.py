"""``la:patchworkparcels`` — Stage 2 Spatial DEM patchwork field parcel tessellation."""

import os
from typing import Dict, Optional

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsField, QgsFields, QgsGeometry, QgsProcessing, QgsProcessingException,
    QgsProcessingParameterBoolean, QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink, QgsProcessingParameterFile,
    QgsProcessingParameterNumber, QgsProcessingParameterPoint,
    QgsProcessingParameterRasterDestination, QgsProcessingParameterRasterLayer,
    QgsWkbTypes,
)

from la.processing.labasealgorithm import LaBaseAlgorithm


class LaPatchworkParcelsAlgorithm(LaBaseAlgorithm):
    DEM = "INPUT_DEM"
    CROP_MASK = "INPUT_CROP_MASK"
    SETTLEMENT = "INPUT_SETTLEMENT"
    GRAZING_MASK = "INPUT_GRAZING_MASK"
    SCENARIO = "INPUT_SCENARIO"
    REGIME = "REGIME"
    TARGET_PARCEL_HA = "TARGET_PARCEL_HA"
    DISTANCE_GRADED_PARCELS = "DISTANCE_GRADED_PARCELS"
    HOUSEHOLDS = "HOUSEHOLDS"
    FALLOW_FRACTION = "FALLOW_FRACTION"
    PERENNIAL_FRACTION = "PERENNIAL_FRACTION"
    CONTOUR_WEIGHT = "CONTOUR_WEIGHT"
    SEED = "SEED"
    OUTPUT_PARCELS = "OUTPUT_PARCELS"
    OUTPUT_STATES = "OUTPUT_STATES"

    GROUP = "Landscape & tenure"
    GROUP_ID = "landscape"

    _REGIME_KEYS = ("scattered", "generational", "block_fallow")

    def name(self) -> str:
        return "patchworkparcels"

    def displayName(self) -> str:
        return self.tr("Patchwork field parcels")

    def shortHelpString(self) -> str:
        return self.tr(
            "Subdivides a cropland catchment mask over a DEM into contour- and slope-aligned "
            "manageable field parcels, separates fixed perennials (olives, grapes) from rotating "
            "annual sown vs. fallow plots under selectable tenure regimes (scattered patchwork, "
            "generational concentric rings, block-fallow musha'), and computes exact pixel-edge "
            "unfenced crop–herd conflict perimeters."
        )

    def initAlgorithm(self, theConfig=None):
        self.addParameter(QgsProcessingParameterRasterLayer(self.DEM, self.tr("DEM")))
        self.addParameter(QgsProcessingParameterRasterLayer(
            self.CROP_MASK, self.tr("Cropland catchment mask (values > 0)")))
        self.addParameter(QgsProcessingParameterPoint(self.SETTLEMENT, self.tr("Settlement location")))
        self.addParameter(QgsProcessingParameterRasterLayer(
            self.GRAZING_MASK, self.tr("Natural grazing catchment mask (optional)"), optional=True))
        self.addParameter(QgsProcessingParameterFile(
            self.SCENARIO, self.tr("Scenario file (*.lascenario.json or *.xml, optional)"),
            behavior=QgsProcessingParameterFile.File,
            fileFilter="Scenarios (*.lascenario.json *.json *.xml)",
            optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.REGIME,
            self.tr("Field layout / tenure regime"),
            options=[
                self.tr("Scattered patchwork"),
                self.tr("Generational rings (thesis)"),
                self.tr("Block-fallowed (musha')"),
            ],
            defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.TARGET_PARCEL_HA,
            self.tr("Target manageable parcel size (ha)"),
            QgsProcessingParameterNumber.Double,
            defaultValue=0.75, minValue=0.05, maxValue=10.0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.DISTANCE_GRADED_PARCELS,
            self.tr("Scale parcel size by distance (smaller inner gardens -> larger outer ard strips)"),
            defaultValue=False))
        self.addParameter(QgsProcessingParameterNumber(
            self.HOUSEHOLDS,
            self.tr("Household count (0 = derive from scenario or cropland area)"),
            QgsProcessingParameterNumber.Integer,
            defaultValue=0, minValue=0, maxValue=5000))
        self.addParameter(QgsProcessingParameterNumber(
            self.FALLOW_FRACTION,
            self.tr("Annual cropland fallow fraction"),
            QgsProcessingParameterNumber.Double,
            defaultValue=0.50, minValue=0.0, maxValue=0.95))
        self.addParameter(QgsProcessingParameterNumber(
            self.PERENNIAL_FRACTION,
            self.tr("Perennial cropland fraction (< 0 = derive from scenario or 0.05)"),
            QgsProcessingParameterNumber.Double,
            defaultValue=-1.0, minValue=-1.0, maxValue=0.95))
        self.addParameter(QgsProcessingParameterNumber(
            self.CONTOUR_WEIGHT,
            self.tr("Terrain contour alignment weight (0 = isotropic, higher = contour hugging)"),
            QgsProcessingParameterNumber.Double,
            defaultValue=0.35, minValue=0.0, maxValue=2.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.SEED,
            self.tr("Random seed for deterministic tessellation"),
            QgsProcessingParameterNumber.Integer,
            defaultValue=42, minValue=0, maxValue=999999))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT_PARCELS, self.tr("Patchwork field parcels"), QgsProcessing.TypeVectorPolygon))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.OUTPUT_STATES,
            self.tr("Crop state raster (1=sown, 2=fallow, 3=perennial)"),
            optional=True,
            createByDefault=False))

    @staticmethod
    def _readAlignedMask(theLayer, theRows: int, theCols: int, theGeoTransform: tuple, theProjection: str):
        """Read a raster mask layer aligned to the DEM grid (via gdal.Warp when needed)."""
        import numpy as np
        from osgeo import gdal

        myDs = gdal.Open(theLayer.source())
        if myDs is None:
            raise QgsProcessingException(f"Could not open raster layer: {theLayer.source()}")
        try:
            mySameShape = (myDs.RasterYSize == theRows and myDs.RasterXSize == theCols)
            mySameGt = all(abs(a - b) < 1e-6 for a, b in zip(myDs.GetGeoTransform(), theGeoTransform))
            if mySameShape and mySameGt:
                myBand = myDs.GetRasterBand(1)
                myArr = myBand.ReadAsArray().astype(np.float64)
                myNoData = myBand.GetNoDataValue()
            else:
                myMinX = float(theGeoTransform[0])
                myMaxX = myMinX + theCols * float(theGeoTransform[1])
                myMaxY = float(theGeoTransform[3])
                myMinY = myMaxY + theRows * float(theGeoTransform[5])
                myBounds = (min(myMinX, myMaxX), min(myMinY, myMaxY), max(myMinX, myMaxX), max(myMinY, myMaxY))
                myWarp = gdal.Warp(
                    "",
                    myDs,
                    format="MEM",
                    width=int(theCols),
                    height=int(theRows),
                    outputBounds=myBounds,
                    dstSRS=theProjection or None,
                    resampleAlg=gdal.GRA_NearestNeighbour,
                )
                if myWarp is None:
                    raise QgsProcessingException(f"Failed to align raster layer: {theLayer.source()}")
                myBand = myWarp.GetRasterBand(1)
                myArr = myBand.ReadAsArray().astype(np.float64)
                myNoData = myBand.GetNoDataValue()
                myWarp = None
        finally:
            myDs = None

        myMask = np.isfinite(myArr) & (myArr > 0.0)
        if myNoData is not None and not (isinstance(myNoData, float) and np.isnan(myNoData)):
            myMask &= (myArr != float(myNoData))
        return myMask

    def processAlgorithm(self, theParameters, theContext, theFeedback):
        import numpy as np
        from osgeo import gdal

        from la.gui.lalayerstyles import LaLayerStyles
        from la.lib import lascenarioio
        from la.lib.laagronomy import classifyCropGroup
        from la.lib.laparcels import tessellatePatchworkParcels
        from la.lib.laraster import _writeGeoTiff
        from la.lib.lautils import LaUtils
        from la.processing.lastylepostprocessor import attachLayerStyle

        self._mPostProcessors = []

        myDemLayer = self.parameterAsRasterLayer(theParameters, self.DEM, theContext)
        myCropLayer = self.parameterAsRasterLayer(theParameters, self.CROP_MASK, theContext)
        if myDemLayer is None:
            raise QgsProcessingException(self.tr("Invalid DEM layer."))
        if myCropLayer is None:
            raise QgsProcessingException(self.tr("Invalid crop mask layer."))

        myDemDs = gdal.Open(myDemLayer.source())
        if myDemDs is None:
            raise QgsProcessingException(self.tr("Could not open DEM raster."))
        try:
            myDemBand = myDemDs.GetRasterBand(1)
            myDemArr = myDemBand.ReadAsArray().astype(np.float64)
            myNoData = myDemBand.GetNoDataValue()
            if myNoData is not None and not (isinstance(myNoData, float) and np.isnan(myNoData)):
                myDemArr[myDemArr == float(myNoData)] = np.nan
            myGeoTransform = myDemDs.GetGeoTransform()
            myProjection = myDemDs.GetProjection()
            myRows, myCols = myDemArr.shape
        finally:
            myDemDs = None

        myCropMask = self._readAlignedMask(myCropLayer, myRows, myCols, myGeoTransform, myProjection)
        myGrazingLayer = self.parameterAsRasterLayer(theParameters, self.GRAZING_MASK, theContext)
        myGrazingMask = (
            self._readAlignedMask(myGrazingLayer, myRows, myCols, myGeoTransform, myProjection)
            if myGrazingLayer is not None
            else None
        )

        myPoint = self.parameterAsPoint(theParameters, self.SETTLEMENT, theContext, myDemLayer.crs())
        mySettlementXY = (float(myPoint.x()), float(myPoint.y()))

        myRegimeIdx = self.parameterAsEnum(theParameters, self.REGIME, theContext)
        myRegime = self._REGIME_KEYS[myRegimeIdx] if 0 <= myRegimeIdx < len(self._REGIME_KEYS) else "scattered"
        myTargetParcelHa = self.parameterAsDouble(theParameters, self.TARGET_PARCEL_HA, theContext)
        myDistanceGraded = self.parameterAsBool(theParameters, self.DISTANCE_GRADED_PARCELS, theContext)
        myHouseholds = self.parameterAsInt(theParameters, self.HOUSEHOLDS, theContext)
        myFallowFraction = self.parameterAsDouble(theParameters, self.FALLOW_FRACTION, theContext)
        myPerennialParam = self.parameterAsDouble(theParameters, self.PERENNIAL_FRACTION, theContext)
        myPerennialFraction: Optional[float] = None if myPerennialParam < 0.0 else float(myPerennialParam)
        myContourWeight = self.parameterAsDouble(theParameters, self.CONTOUR_WEIGHT, theContext)
        mySeed = self.parameterAsInt(theParameters, self.SEED, theContext)

        myCropShares: Optional[Dict[str, float]] = None
        myScenarioPath = self.parameterAsFile(theParameters, self.SCENARIO, theContext)
        if myScenarioPath:
            if not os.path.exists(myScenarioPath):
                raise QgsProcessingException(self.tr(f"Scenario file not found: {myScenarioPath}"))
            LaUtils.clearRegistries()
            try:
                if lascenarioio.isXmlScenario(myScenarioPath):
                    myModel, myCrops, myAnimals, _ = lascenarioio.loadXmlScenario(myScenarioPath)
                else:
                    myModel, myCrops, myAnimals, _ = lascenarioio.fromDict(lascenarioio.loadFile(myScenarioPath))
                myModel.mCropsMap = dict(myCrops)
                myModel.mAnimalsMap = dict(myAnimals)
                if myModel.mIncludeDairy:
                    myModel.doCalcsPlantsFirstIncludeDairy() if myModel.mBaseOnPlants else myModel.doCalcsAnimalsFirstIncludeDairy()
                else:
                    myModel.doCalcsPlantsFirstDairySeparate() if myModel.mBaseOnPlants else myModel.doCalcsAnimalsFirstDairySeparate()

                myCropShares = {}
                myAnnualSownHa = 0.0
                myAnnualFallowHa = 0.0
                for myGuid, myTotHa in (myModel.mAreaTargetsCropsMap or {}).items():
                    myCrop = LaUtils.getCrop(myGuid)
                    myName = myCrop.name if myCrop is not None else str(myGuid)
                    mySown = float((myModel.mAreaTargetsCropsSownMap or {}).get(myGuid, myTotHa) or 0.0)
                    myFallow = float((myModel.mAreaTargetsCropsFallowMap or {}).get(myGuid, 0.0) or 0.0)
                    if mySown > 0.0:
                        myCropShares[myName] = myCropShares.get(myName, 0.0) + mySown
                    if classifyCropGroup(myName) != "perennial":
                        myAnnualSownHa += mySown
                        myAnnualFallowHa += myFallow

                if myHouseholds <= 0:
                    myHhSize = float(getattr(myModel, "mHouseholdSize", 6.0) or 6.0)
                    myHouseholds = max(1, int(round(myModel.mPopulation / max(myHhSize, 1.0))))
                if (myAnnualSownHa + myAnnualFallowHa) > 0.0:
                    myFallowFraction = myAnnualFallowHa / (myAnnualSownHa + myAnnualFallowHa)
            finally:
                LaUtils.clearRegistries()

        if myHouseholds <= 0:
            myCellHa = abs(float(myGeoTransform[1]) * float(myGeoTransform[5])) / 10000.0
            myApproxCropHa = float(np.sum(myCropMask)) * myCellHa
            myHouseholds = max(1, int(round(myApproxCropHa / 4.0)))

        try:
            myResult = tessellatePatchworkParcels(
                theDem=myDemArr,
                theGeoTransform=myGeoTransform,
                theCropMask=myCropMask,
                theSettlementXY=mySettlementXY,
                theGrazingMask=myGrazingMask,
                theTargetParcelHa=myTargetParcelHa,
                theHouseholdCount=myHouseholds,
                theRegime=myRegime,
                theCropShares=myCropShares,
                theFallowFraction=myFallowFraction,
                thePerennialFraction=myPerennialFraction,
                theContourWeight=myContourWeight,
                theSeed=mySeed,
                theDistanceGradedSize=myDistanceGraded,
            )
        except ValueError as e:
            raise QgsProcessingException(str(e))

        myFields = QgsFields()
        myFields.append(QgsField("parcel_id", QVariant.Int))
        myFields.append(QgsField("household_id", QVariant.Int))
        myFields.append(QgsField("tenure_tier", QVariant.String))
        myFields.append(QgsField("state", QVariant.String))
        myFields.append(QgsField("crop_name", QVariant.String))
        myFields.append(QgsField("crop_group", QVariant.String))
        myFields.append(QgsField("area_ha", QVariant.Double))
        myFields.append(QgsField("dist_m", QVariant.Double))
        myFields.append(QgsField("mean_elev_m", QVariant.Double))
        myFields.append(QgsField("mean_slope_deg", QVariant.Double))
        myFields.append(QgsField("exposed_edge_m", QVariant.Double))

        mySink, myDestination = self.parameterAsSink(
            theParameters,
            self.OUTPUT_PARCELS,
            theContext,
            myFields,
            QgsWkbTypes.MultiPolygon,
            myDemLayer.crs(),
        )
        if mySink is None:
            raise QgsProcessingException(self.tr("Could not create the patchwork parcels layer."))

        myTotal = max(1, len(myResult.mParcels))
        for myIdx, myRec in enumerate(myResult.mParcels):
            if theFeedback.isCanceled():
                break
            myPolyList = myResult.mPolygonsByParcelId.get(myRec.mParcelId, [])
            if not myPolyList:
                continue
            myGeoms = [self.ringToGeometry(g["coordinates"]) for g in myPolyList]
            myGeom = myGeoms[0] if len(myGeoms) == 1 else QgsGeometry.collectGeometry(myGeoms)
            myGeom.convertToMultiType()
            mySink.addFeature(
                self.makeFeature(
                    myGeom,
                    [
                        int(myRec.mParcelId),
                        int(myRec.mHouseholdId),
                        myRec.mTenureTier,
                        myRec.mState,
                        myRec.mCropName,
                        myRec.mCropGroup,
                        round(myRec.mAreaHa, 4),
                        round(myRec.mDistanceM, 2),
                        round(myRec.mMeanElevM, 2),
                        round(myRec.mMeanSlopeDeg, 2),
                        round(myRec.mExposedEdgeM, 2),
                    ],
                )
            )
            theFeedback.setProgress(int(100 * (myIdx + 1) / myTotal))

        myStats = myResult.mBoundaryStats
        theFeedback.pushInfo(
            self.tr(
                f"Tessellated {len(myResult.mParcels)} parcels ({myResult.mTotalCropHa:.1f} ha total: "
                f"{myResult.mSownHa:.1f} sown / {myResult.mFallowHa:.1f} fallow / "
                f"{myResult.mPerennialHa:.1f} perennial) under '{myResult.mRegime}'. "
                f"Vulnerable interface: {myStats.mTotalVulnerableEdgeKm:.2f} km "
                f"(sown-fallow {myStats.mSownToFallowEdgeKm:.2f} km, "
                f"sown-grazing {myStats.mSownToGrazingEdgeKm:.2f} km, "
                f"perennial {myStats.mPerennialExposedEdgeKm:.2f} km)."
            )
        )

        myOutputs = {
            self.OUTPUT_PARCELS: myDestination,
            "PARCEL_COUNT": len(myResult.mParcels),
            "TOTAL_AREA_HA": round(myResult.mTotalCropHa, 3),
            "TOTAL_VULNERABLE_EDGE_KM": round(myStats.mTotalVulnerableEdgeKm, 3),
            "SOWN_FALLOW_EDGE_KM": round(myStats.mSownToFallowEdgeKm, 3),
            "SOWN_GRAZING_EDGE_KM": round(myStats.mSownToGrazingEdgeKm, 3),
            "PERENNIAL_EDGE_KM": round(myStats.mPerennialExposedEdgeKm, 3),
        }
        myStatesPath = self.parameterAsOutputLayer(theParameters, self.OUTPUT_STATES, theContext)
        if myStatesPath and myResult.mStateGrid is not None:
            _writeGeoTiff(
                myStatesPath,
                myResult.mStateGrid.astype(np.uint8),
                myGeoTransform,
                myProjection,
                np.uint8,
                0,
            )
            myOutputs[self.OUTPUT_STATES] = myStatesPath

        attachLayerStyle(self, theContext, myDestination, LaLayerStyles.applyPatchworkParcelsStyle)
        if myStatesPath:
            attachLayerStyle(self, theContext, myStatesPath, LaLayerStyles.applyCropStateRasterStyle)

        return myOutputs
