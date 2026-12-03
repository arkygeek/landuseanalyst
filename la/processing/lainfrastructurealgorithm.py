"""``la:microinfrastructure`` — Stage 3 Intra-catchment canals, footpaths & droveways."""

import os
from typing import Dict, Optional

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProcessing,
    QgsProcessingException, QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink, QgsProcessingParameterFile,
    QgsProcessingParameterNumber, QgsProcessingParameterPoint,
    QgsProcessingParameterRasterDestination,
    QgsProcessingParameterRasterLayer, QgsWkbTypes,
)

from la.processing.labasealgorithm import LaBaseAlgorithm


class LaMicroInfrastructureAlgorithm(LaBaseAlgorithm):
    DEM = "INPUT_DEM"
    CROP_MASK = "INPUT_CROP_MASK"
    SETTLEMENT = "INPUT_SETTLEMENT"
    GRAZING_MASK = "INPUT_GRAZING_MASK"
    SCENARIO = "INPUT_SCENARIO"
    REGIME = "REGIME"
    TARGET_PARCEL_HA = "TARGET_PARCEL_HA"
    HOUSEHOLDS = "HOUSEHOLDS"
    FALLOW_FRACTION = "FALLOW_FRACTION"
    PERENNIAL_FRACTION = "PERENNIAL_FRACTION"
    CONTOUR_WEIGHT = "CONTOUR_WEIGHT"
    SEED = "SEED"
    MAX_CANALS = "MAX_CANALS"
    MAX_CANAL_GRADIENT = "MAX_CANAL_GRADIENT"
    COMMAND_DISTANCE_M = "COMMAND_DISTANCE_M"
    SOWN_INTERIOR_PENALTY = "SOWN_INTERIOR_PENALTY"
    HERD_CROP_PENALTY = "HERD_CROP_PENALTY"
    DROVEWAY_SECTORS = "DROVEWAY_SECTORS"
    OUTPUT_CANALS = "OUTPUT_CANALS"
    OUTPUT_FOOTPATHS = "OUTPUT_FOOTPATHS"
    OUTPUT_DROVEWAYS = "OUTPUT_DROVEWAYS"
    OUTPUT_TRAFFIC = "OUTPUT_TRAFFIC"

    GROUP = "Landscape & tenure"
    GROUP_ID = "landscape"

    _REGIME_KEYS = ("scattered", "generational", "block_fallow")

    def name(self) -> str:
        return "microinfrastructure"

    def displayName(self) -> str:
        return self.tr("Intra-catchment canals, footpaths & droveways")

    def shortHelpString(self) -> str:
        return self.tr(
            "Tessellates cropland parcels over a DEM and models intra-catchment micro-infrastructure: "
            "(1) D8 wadi detection and strictly non-increasing gravity-fed irrigation canals, "
            "(2) headland-constrained farmer footpaths with viticulture trail-erosion risk flags, and "
            "(3) livestock droveways avoiding vulnerable standing crops to reach outer pastures."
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
            self.TARGET_PARCEL_HA, self.tr("Target manageable parcel size (ha)"),
            QgsProcessingParameterNumber.Double, defaultValue=0.75, minValue=0.05, maxValue=10.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.HOUSEHOLDS, self.tr("Household count (0 = derive from scenario or cropland area)"),
            QgsProcessingParameterNumber.Integer, defaultValue=0, minValue=0, maxValue=5000))
        self.addParameter(QgsProcessingParameterNumber(
            self.FALLOW_FRACTION, self.tr("Annual cropland fallow fraction"),
            QgsProcessingParameterNumber.Double, defaultValue=0.50, minValue=0.0, maxValue=0.95))
        self.addParameter(QgsProcessingParameterNumber(
            self.PERENNIAL_FRACTION, self.tr("Perennial cropland fraction (< 0 = derive from scenario or 0.05)"),
            QgsProcessingParameterNumber.Double, defaultValue=-1.0, minValue=-1.0, maxValue=0.95))
        self.addParameter(QgsProcessingParameterNumber(
            self.CONTOUR_WEIGHT, self.tr("Terrain contour alignment weight"),
            QgsProcessingParameterNumber.Double, defaultValue=0.35, minValue=0.0, maxValue=2.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.SEED, self.tr("Random seed for deterministic tessellation"),
            QgsProcessingParameterNumber.Integer, defaultValue=42, minValue=0, maxValue=999999))
        self.addParameter(QgsProcessingParameterNumber(
            self.MAX_CANALS, self.tr("Maximum wadi off-take canals"),
            QgsProcessingParameterNumber.Integer, defaultValue=3, minValue=0, maxValue=12))
        self.addParameter(QgsProcessingParameterNumber(
            self.MAX_CANAL_GRADIENT, self.tr("Maximum gravity canal slope gradient (rise/run)"),
            QgsProcessingParameterNumber.Double, defaultValue=0.035, minValue=0.002, maxValue=0.20))
        self.addParameter(QgsProcessingParameterNumber(
            self.COMMAND_DISTANCE_M, self.tr("Canal irrigation command distance (m)"),
            QgsProcessingParameterNumber.Double, defaultValue=120.0, minValue=10.0, maxValue=1000.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.SOWN_INTERIOR_PENALTY, self.tr("Footpath crossing penalty through standing crop interiors (x)"),
            QgsProcessingParameterNumber.Double, defaultValue=4.0, minValue=1.0, maxValue=50.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.HERD_CROP_PENALTY, self.tr("Livestock droveway penalty through standing crops (x)"),
            QgsProcessingParameterNumber.Double, defaultValue=50.0, minValue=1.0, maxValue=200.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.DROVEWAY_SECTORS, self.tr("Outer grazing droveway sectors"),
            QgsProcessingParameterNumber.Integer, defaultValue=6, minValue=0, maxValue=24))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT_CANALS, self.tr("Irrigation canals"), QgsProcessing.TypeVectorLine))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT_FOOTPATHS, self.tr("Farmer footpaths"), QgsProcessing.TypeVectorLine))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT_DROVEWAYS, self.tr("Livestock droveways"), QgsProcessing.TypeVectorLine))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.OUTPUT_TRAFFIC, self.tr("Footpath wear density raster"), optional=True, createByDefault=False))

    @staticmethod
    def _lineGeometry(theCoords) -> QgsGeometry:
        return QgsGeometry.fromPolylineXY([QgsPointXY(float(x), float(y)) for x, y in theCoords])

    def processAlgorithm(self, theParameters, theContext, theFeedback):
        import numpy as np
        from osgeo import gdal

        from la.gui.lalayerstyles import LaLayerStyles
        from la.lib import lascenarioio
        from la.lib.laagronomy import classifyCropGroup
        from la.lib.lainfrastructure import analyzeMicroInfrastructure
        from la.lib.laparcels import tessellatePatchworkParcels
        from la.lib.laraster import _writeGeoTiff
        from la.lib.lautils import LaUtils
        from la.processing.lapatchworkalgorithm import LaPatchworkParcelsAlgorithm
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

        myCropMask = LaPatchworkParcelsAlgorithm._readAlignedMask(myCropLayer, myRows, myCols, myGeoTransform, myProjection)
        myGrazingLayer = self.parameterAsRasterLayer(theParameters, self.GRAZING_MASK, theContext)
        myGrazingMask = (
            LaPatchworkParcelsAlgorithm._readAlignedMask(myGrazingLayer, myRows, myCols, myGeoTransform, myProjection)
            if myGrazingLayer is not None
            else None
        )

        myPoint = self.parameterAsPoint(theParameters, self.SETTLEMENT, theContext, myDemLayer.crs())
        mySettlementXY = (float(myPoint.x()), float(myPoint.y()))

        myRegimeIdx = self.parameterAsEnum(theParameters, self.REGIME, theContext)
        myRegime = self._REGIME_KEYS[myRegimeIdx] if 0 <= myRegimeIdx < len(self._REGIME_KEYS) else "scattered"
        myTargetParcelHa = self.parameterAsDouble(theParameters, self.TARGET_PARCEL_HA, theContext)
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
            myPatchwork = tessellatePatchworkParcels(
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
            )
            theFeedback.setProgress(35)
            myInfra = analyzeMicroInfrastructure(
                theDem=myDemArr,
                theGeoTransform=myGeoTransform,
                thePatchwork=myPatchwork,
                theSettlementXY=mySettlementXY,
                theGrazingMask=myGrazingMask,
                theMaxCanals=self.parameterAsInt(theParameters, self.MAX_CANALS, theContext),
                theMaxCanalGradient=self.parameterAsDouble(theParameters, self.MAX_CANAL_GRADIENT, theContext),
                theCommandDistanceM=self.parameterAsDouble(theParameters, self.COMMAND_DISTANCE_M, theContext),
                theSownInteriorPenalty=self.parameterAsDouble(theParameters, self.SOWN_INTERIOR_PENALTY, theContext),
                theHerdCropPenalty=self.parameterAsDouble(theParameters, self.HERD_CROP_PENALTY, theContext),
                theDrovewaySectors=self.parameterAsInt(theParameters, self.DROVEWAY_SECTORS, theContext),
            )
        except ValueError as e:
            raise QgsProcessingException(str(e))

        # 1. Canals sink
        myCanalFields = QgsFields()
        myCanalFields.append(QgsField("canal_id", QVariant.Int))
        myCanalFields.append(QgsField("length_m", QVariant.Double))
        myCanalFields.append(QgsField("start_elev_m", QVariant.Double))
        myCanalFields.append(QgsField("end_elev_m", QVariant.Double))
        myCanalFields.append(QgsField("mean_grad", QVariant.Double))
        myCanalFields.append(QgsField("command_parcels", QVariant.Int))
        myCanalFields.append(QgsField("command_ha", QVariant.Double))
        myCanalSink, myCanalDest = self.parameterAsSink(
            theParameters, self.OUTPUT_CANALS, theContext, myCanalFields, QgsWkbTypes.LineString, myDemLayer.crs())
        if myCanalSink is None:
            raise QgsProcessingException(self.tr("Could not create irrigation canals layer."))
        for myC in myInfra.mCanals:
            if len(myC.mCoordinates) < 2:
                continue
            myCanalSink.addFeature(self.makeFeature(
                self._lineGeometry(myC.mCoordinates),
                [
                    int(myC.mCanalId),
                    round(myC.mLengthM, 2),
                    round(myC.mStartElevM, 2),
                    round(myC.mEndElevM, 2),
                    round(myC.mMeanGradient, 5),
                    len(myC.mCommandParcelIds),
                    round(myC.mCommandAreaHa, 3),
                ],
            ))

        # 2. Footpaths sink
        myFootFields = QgsFields()
        myFootFields.append(QgsField("path_id", QVariant.Int))
        myFootFields.append(QgsField("parcel_id", QVariant.Int))
        myFootFields.append(QgsField("household_id", QVariant.Int))
        myFootFields.append(QgsField("crop_name", QVariant.String))
        myFootFields.append(QgsField("crop_group", QVariant.String))
        myFootFields.append(QgsField("length_m", QVariant.Double))
        myFootFields.append(QgsField("cost_s", QVariant.Double))
        myFootFields.append(QgsField("peak_traffic", QVariant.Int))
        myFootFields.append(QgsField("interior_pct", QVariant.Double))
        myFootFields.append(QgsField("mean_slope_deg", QVariant.Double))
        myFootFields.append(QgsField("erosion_risk", QVariant.String))
        myFootSink, myFootDest = self.parameterAsSink(
            theParameters, self.OUTPUT_FOOTPATHS, theContext, myFootFields, QgsWkbTypes.LineString, myDemLayer.crs())
        if myFootSink is None:
            raise QgsProcessingException(self.tr("Could not create farmer footpaths layer."))
        for myF in myInfra.mFootpaths:
            if len(myF.mCoordinates) < 2:
                continue
            myFootSink.addFeature(self.makeFeature(
                self._lineGeometry(myF.mCoordinates),
                [
                    int(myF.mPathId),
                    int(myF.mTargetParcelId),
                    int(myF.mHouseholdId),
                    myF.mCropName,
                    myF.mCropGroup,
                    round(myF.mLengthM, 2),
                    round(myF.mCostSec, 2),
                    int(myF.mPeakTraffic),
                    round(myF.mInteriorCrossPct, 2),
                    round(myF.mMeanSlopeDeg, 2),
                    myF.mErosionRisk,
                ],
            ))

        # 3. Droveways sink
        myDroveFields = QgsFields()
        myDroveFields.append(QgsField("drove_id", QVariant.Int))
        myDroveFields.append(QgsField("sector_deg", QVariant.Double))
        myDroveFields.append(QgsField("length_m", QVariant.Double))
        myDroveFields.append(QgsField("cost_s", QVariant.Double))
        myDroveFields.append(QgsField("conflict_adj_m", QVariant.Double))
        myDroveFields.append(QgsField("crop_intrusion_m", QVariant.Double))
        myDroveFields.append(QgsField("peak_traffic", QVariant.Int))
        myDroveSink, myDroveDest = self.parameterAsSink(
            theParameters, self.OUTPUT_DROVEWAYS, theContext, myDroveFields, QgsWkbTypes.LineString, myDemLayer.crs())
        if myDroveSink is None:
            raise QgsProcessingException(self.tr("Could not create livestock droveways layer."))
        for myD in myInfra.mDroveways:
            if len(myD.mCoordinates) < 2:
                continue
            myDroveSink.addFeature(self.makeFeature(
                self._lineGeometry(myD.mCoordinates),
                [
                    int(myD.mDroveId),
                    round(myD.mSectorDeg, 1),
                    round(myD.mLengthM, 2),
                    round(myD.mCostSec, 2),
                    round(myD.mConflictAdjacentM, 2),
                    round(myD.mCropIntrusionM, 2),
                    int(myD.mPeakTraffic),
                ],
            ))

        theFeedback.pushInfo(
            self.tr(
                f"Micro-infrastructure: {len(myInfra.mCanals)} canal(s) commanding "
                f"{len(myInfra.mIrrigatedParcelIds)} parcels ({myInfra.mIrrigatedAreaHa:.1f} ha); "
                f"{len(myInfra.mFootpaths)} footpaths (mean crop-interior crossing {myInfra.mMeanFootpathInteriorPct:.1f}%, "
                f"{myInfra.mViticultureHighErosionCount} high-erosion perennial trails); "
                f"{len(myInfra.mDroveways)} droveways (crop-conflict length {myInfra.mTotalDrovewayConflictKm:.2f} km)."
            )
        )

        myOutputs = {
            self.OUTPUT_CANALS: myCanalDest,
            self.OUTPUT_FOOTPATHS: myFootDest,
            self.OUTPUT_DROVEWAYS: myDroveDest,
            "CANAL_COUNT": len(myInfra.mCanals),
            "IRRIGATED_PARCELS": len(myInfra.mIrrigatedParcelIds),
            "IRRIGATED_HA": round(myInfra.mIrrigatedAreaHa, 3),
            "FOOTPATH_COUNT": len(myInfra.mFootpaths),
            "FOOTPATH_INTERIOR_PCT": round(myInfra.mMeanFootpathInteriorPct, 2),
            "DROVEWAY_COUNT": len(myInfra.mDroveways),
            "DROVEWAY_CONFLICT_KM": round(myInfra.mTotalDrovewayConflictKm, 3),
            "VITICULTURE_HIGH_EROSION_PATHS": int(myInfra.mViticultureHighErosionCount),
        }

        myTrafficPath = self.parameterAsOutputLayer(theParameters, self.OUTPUT_TRAFFIC, theContext)
        if myTrafficPath and myInfra.mFootpathDensity is not None:
            _writeGeoTiff(
                myTrafficPath,
                myInfra.mFootpathDensity.astype(np.int32),
                myGeoTransform,
                myProjection,
                np.int32,
                0,
            )
            myOutputs[self.OUTPUT_TRAFFIC] = myTrafficPath

        attachLayerStyle(self, theContext, myCanalDest, LaLayerStyles.applyCanalsStyle)
        attachLayerStyle(self, theContext, myFootDest, LaLayerStyles.applyFootpathsStyle)
        attachLayerStyle(self, theContext, myDroveDest, LaLayerStyles.applyDrovewaysStyle)
        if myTrafficPath:
            attachLayerStyle(self, theContext, myTrafficPath, LaLayerStyles.applyTrafficDensityStyle)

        theFeedback.setProgress(100)
        return myOutputs
