"""``la:agenticsimulation`` — Stage 4 Dynamic multi-generation agentic landscape simulator."""

import csv
from typing import Optional

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProcessing,
    QgsProcessingException, QgsProcessingParameterBoolean,
    QgsProcessingParameterEnum, QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFileDestination, QgsProcessingParameterNumber,
    QgsProcessingParameterPoint, QgsProcessingParameterRasterLayer, QgsWkbTypes,
)

from la.processing.labasealgorithm import LaBaseAlgorithm


class LaAgenticSimulationAlgorithm(LaBaseAlgorithm):
    DEM = "INPUT_DEM"
    ARABLE_MASK = "INPUT_ARABLE_MASK"
    SETTLEMENT = "INPUT_SETTLEMENT"
    GRAZING_MASK = "INPUT_GRAZING_MASK"
    REGIME = "REGIME"
    YEARS = "YEARS"
    INITIAL_POP = "INITIAL_POP"
    ANNUAL_GROWTH_RATE = "ANNUAL_GROWTH_RATE"
    HOUSEHOLD_SIZE = "HOUSEHOLD_SIZE"
    TARGET_PARCEL_HA = "TARGET_PARCEL_HA"
    DISTANCE_GRADED_PARCELS = "DISTANCE_GRADED_PARCELS"
    CONFINEMENT_STRATEGY = "CONFINEMENT_STRATEGY"
    DUNG_DIVERSION_PCT = "DUNG_DIVERSION_PCT"
    LEGUME_SHARE = "LEGUME_SHARE"
    PERENNIAL_SHARE = "PERENNIAL_SHARE"
    FALLOW_FRACTION = "FALLOW_FRACTION"
    SATELLITE_RADIUS_KM = "SATELLITE_RADIUS_KM"
    SEED = "SEED"
    OUTPUT_FINAL_PARCELS = "OUTPUT_FINAL_PARCELS"
    OUTPUT_HAMLETS = "OUTPUT_HAMLETS"
    OUTPUT_TRAJECTORY_CSV = "OUTPUT_TRAJECTORY_CSV"

    GROUP = "Landscape & tenure"
    GROUP_ID = "landscape"

    _REGIME_KEYS = ("scattered", "generational", "block_fallow")
    _CONFINEMENT_KEYS = (
        "extensive_grazing",
        "night_folding",
        "stall_corral",
        "integrated_rooting_folding",
    )

    def name(self) -> str:
        return "agenticsimulation"

    def displayName(self) -> str:
        return self.tr("Agentic multi-generation landscape simulator")

    def shortHelpString(self) -> str:
        return self.tr(
            "Runs a multi-year / multi-generation agentic landscape simulation over a DEM arable "
            "domain, coupling household demographic growth, inheritance and fissioning, legume/cereal "
            "soil nitrogen dynamics, canal irrigation prestige, unfenced crop-edge conflict, and "
            "autonomous budding/engulfment of satellite pastoral hamlets (thesis Ch. 5 pp. 317–355)."
        )

    def initAlgorithm(self, theConfig=None):
        self.addParameter(QgsProcessingParameterRasterLayer(self.DEM, self.tr("DEM")))
        self.addParameter(QgsProcessingParameterRasterLayer(
            self.ARABLE_MASK, self.tr("Potentially arable land mask (values > 0)")))
        self.addParameter(QgsProcessingParameterPoint(self.SETTLEMENT, self.tr("Settlement location")))
        self.addParameter(QgsProcessingParameterRasterLayer(
            self.GRAZING_MASK, self.tr("Outer grazing mask (optional)"), optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.REGIME,
            self.tr("Field layout / tenure regime"),
            options=[
                self.tr("Scattered patchwork"),
                self.tr("Generational rings (thesis)"),
                self.tr("Block-fallowed (musha')"),
            ],
            defaultValue=1))
        self.addParameter(QgsProcessingParameterNumber(
            self.YEARS, self.tr("Simulation horizon (years)"),
            QgsProcessingParameterNumber.Integer, defaultValue=60, minValue=1, maxValue=300))
        self.addParameter(QgsProcessingParameterNumber(
            self.INITIAL_POP, self.tr("Initial settlement population"),
            QgsProcessingParameterNumber.Integer, defaultValue=120, minValue=10, maxValue=10000))
        self.addParameter(QgsProcessingParameterNumber(
            self.ANNUAL_GROWTH_RATE, self.tr("Annual demographic growth rate"),
            QgsProcessingParameterNumber.Double, defaultValue=0.025, minValue=-0.05, maxValue=0.10))
        self.addParameter(QgsProcessingParameterNumber(
            self.HOUSEHOLD_SIZE, self.tr("Mean household size (people)"),
            QgsProcessingParameterNumber.Double, defaultValue=6.0, minValue=2.0, maxValue=20.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.TARGET_PARCEL_HA, self.tr("Target manageable parcel size (ha)"),
            QgsProcessingParameterNumber.Double, defaultValue=0.75, minValue=0.05, maxValue=10.0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.DISTANCE_GRADED_PARCELS,
            self.tr("Scale parcel size by distance (smaller inner gardens -> larger outer fields)"),
            defaultValue=False))
        self.addParameter(QgsProcessingParameterEnum(
            self.CONFINEMENT_STRATEGY,
            self.tr("Animal confinement & manuring strategy"),
            options=[
                self.tr("Extensive / free fallow grazing"),
                self.tr("Intentional night folding / hurdling"),
                self.tr("Stall / corral penning + inner-ring carting"),
                self.tr("Post-harvest pig rooting + autumn folding"),
            ],
            defaultValue=1))
        self.addParameter(QgsProcessingParameterNumber(
            self.DUNG_DIVERSION_PCT,
            self.tr("Collectable dung diverted to fuel / building temper (%)"),
            QgsProcessingParameterNumber.Double, defaultValue=50.0, minValue=0.0, maxValue=100.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.LEGUME_SHARE, self.tr("Legume share of annual sown area (0..1)"),
            QgsProcessingParameterNumber.Double, defaultValue=0.15, minValue=0.0, maxValue=1.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.PERENNIAL_SHARE, self.tr("Perennial share of claimed cropland (0..0.8)"),
            QgsProcessingParameterNumber.Double, defaultValue=0.10, minValue=0.0, maxValue=0.80))
        self.addParameter(QgsProcessingParameterNumber(
            self.FALLOW_FRACTION, self.tr("Annual fallow fraction (0..0.9)"),
            QgsProcessingParameterNumber.Double, defaultValue=0.50, minValue=0.0, maxValue=0.90))
        self.addParameter(QgsProcessingParameterNumber(
            self.SATELLITE_RADIUS_KM, self.tr("Arable-ring radius threshold for satellite hamlets (km)"),
            QgsProcessingParameterNumber.Double, defaultValue=0.90, minValue=0.10, maxValue=10.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.SEED, self.tr("Random seed"),
            QgsProcessingParameterNumber.Integer, defaultValue=42, minValue=0, maxValue=999999))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT_FINAL_PARCELS, self.tr("Final multi-year parcels"), QgsProcessing.TypeVectorPolygon))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT_HAMLETS, self.tr("Satellite pastoral hamlets"), QgsProcessing.TypeVectorPoint))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.OUTPUT_TRAJECTORY_CSV,
            self.tr("Annual simulation trajectory CSV"),
            fileFilter="CSV files (*.csv)",
            optional=True,
            createByDefault=False))

    def processAlgorithm(self, theParameters, theContext, theFeedback):
        import numpy as np
        from osgeo import gdal

        from la.gui.lalayerstyles import LaLayerStyles
        from la.lib.lasimulation import runAgenticSimulation
        from la.processing.lapatchworkalgorithm import LaPatchworkParcelsAlgorithm
        from la.processing.lastylepostprocessor import attachLayerStyle

        self._mPostProcessors = []

        myDemLayer = self.parameterAsRasterLayer(theParameters, self.DEM, theContext)
        myArableLayer = self.parameterAsRasterLayer(theParameters, self.ARABLE_MASK, theContext)
        if myDemLayer is None:
            raise QgsProcessingException(self.tr("Invalid DEM layer."))
        if myArableLayer is None:
            raise QgsProcessingException(self.tr("Invalid arable mask layer."))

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

        myArableMask = LaPatchworkParcelsAlgorithm._readAlignedMask(
            myArableLayer, myRows, myCols, myGeoTransform, myProjection
        )
        myGrazingLayer = self.parameterAsRasterLayer(theParameters, self.GRAZING_MASK, theContext)
        myGrazingMask = (
            LaPatchworkParcelsAlgorithm._readAlignedMask(
                myGrazingLayer, myRows, myCols, myGeoTransform, myProjection
            )
            if myGrazingLayer is not None
            else None
        )

        myPoint = self.parameterAsPoint(theParameters, self.SETTLEMENT, theContext, myDemLayer.crs())
        mySettlementXY = (float(myPoint.x()), float(myPoint.y()))
        myRegimeIdx = self.parameterAsEnum(theParameters, self.REGIME, theContext)
        myRegime = self._REGIME_KEYS[myRegimeIdx] if 0 <= myRegimeIdx < len(self._REGIME_KEYS) else "generational"
        myConfIdx = self.parameterAsEnum(theParameters, self.CONFINEMENT_STRATEGY, theContext)
        myConfKey = (
            self._CONFINEMENT_KEYS[myConfIdx]
            if 0 <= myConfIdx < len(self._CONFINEMENT_KEYS)
            else "night_folding"
        )

        try:
            myRes = runAgenticSimulation(
                theDem=myDemArr,
                theGeoTransform=myGeoTransform,
                theArableMask=myArableMask,
                theSettlementXY=mySettlementXY,
                theGrazingMask=myGrazingMask,
                theYears=self.parameterAsInt(theParameters, self.YEARS, theContext),
                theInitialPopulation=self.parameterAsInt(theParameters, self.INITIAL_POP, theContext),
                theAnnualGrowthRate=self.parameterAsDouble(theParameters, self.ANNUAL_GROWTH_RATE, theContext),
                theHouseholdSize=self.parameterAsDouble(theParameters, self.HOUSEHOLD_SIZE, theContext),
                theTargetParcelHa=self.parameterAsDouble(theParameters, self.TARGET_PARCEL_HA, theContext),
                theRegime=myRegime,
                theLegumeShare=self.parameterAsDouble(theParameters, self.LEGUME_SHARE, theContext),
                thePerennialShare=self.parameterAsDouble(theParameters, self.PERENNIAL_SHARE, theContext),
                theFallowFraction=self.parameterAsDouble(theParameters, self.FALLOW_FRACTION, theContext),
                theSatelliteRadiusThresholdKm=self.parameterAsDouble(theParameters, self.SATELLITE_RADIUS_KM, theContext),
                theSeed=self.parameterAsInt(theParameters, self.SEED, theContext),
                theConfinementStrategy=myConfKey,
                theDungDiversionPct=self.parameterAsDouble(theParameters, self.DUNG_DIVERSION_PCT, theContext),
                theDistanceGradedParcels=self.parameterAsBool(theParameters, self.DISTANCE_GRADED_PARCELS, theContext),
            )
        except ValueError as e:
            raise QgsProcessingException(str(e))

        # 1. Final parcels sink
        myParcelFields = QgsFields()
        myParcelFields.append(QgsField("parcel_id", QVariant.Int))
        myParcelFields.append(QgsField("household_id", QVariant.Int))
        myParcelFields.append(QgsField("generation", QVariant.Int))
        myParcelFields.append(QgsField("tenure_years", QVariant.Int))
        myParcelFields.append(QgsField("state", QVariant.String))
        myParcelFields.append(QgsField("crop_group", QVariant.String))
        myParcelFields.append(QgsField("irrigated", QVariant.Int))
        myParcelFields.append(QgsField("soil_n_kg_ha", QVariant.Double))
        myParcelFields.append(QgsField("yield_mult", QVariant.Double))
        myParcelFields.append(QgsField("area_ha", QVariant.Double))
        myParcelFields.append(QgsField("dist_m", QVariant.Double))

        myParcelSink, myParcelDest = self.parameterAsSink(
            theParameters,
            self.OUTPUT_FINAL_PARCELS,
            theContext,
            myParcelFields,
            QgsWkbTypes.MultiPolygon,
            myDemLayer.crs(),
        )
        if myParcelSink is None:
            raise QgsProcessingException(self.tr("Could not create final parcels layer."))

        for mySnap in myRes.mFinalParcels:
            myPolyList = myRes.mPolygonsByParcelId.get(mySnap.mParcelId, [])
            if not myPolyList:
                continue
            myGeoms = [self.ringToGeometry(g["coordinates"]) for g in myPolyList]
            myGeom = myGeoms[0] if len(myGeoms) == 1 else QgsGeometry.collectGeometry(myGeoms)
            myGeom.convertToMultiType()
            myParcelSink.addFeature(
                self.makeFeature(
                    myGeom,
                    [
                        int(mySnap.mParcelId),
                        int(mySnap.mHouseholdId),
                        int(mySnap.mGeneration),
                        int(mySnap.mTenureYears),
                        mySnap.mState,
                        mySnap.mCropGroup,
                        1 if mySnap.mIsIrrigated else 0,
                        round(mySnap.mSoilNKgHa, 2),
                        round(mySnap.mYieldMultiplier, 3),
                        round(mySnap.mAreaHa, 4),
                        round(mySnap.mDistanceM, 2),
                    ],
                )
            )

        # 2. Satellite hamlets sink
        myHamletFields = QgsFields()
        myHamletFields.append(QgsField("hamlet_id", QVariant.Int))
        myHamletFields.append(QgsField("household_id", QVariant.Int))
        myHamletFields.append(QgsField("founded_yr", QVariant.Int))
        myHamletFields.append(QgsField("abandoned_yr", QVariant.Int))
        myHamletFields.append(QgsField("active", QVariant.Int))
        myHamletFields.append(QgsField("dist_m", QVariant.Double))
        myHamletFields.append(QgsField("reason", QVariant.String))

        myHamletSink, myHamletDest = self.parameterAsSink(
            theParameters,
            self.OUTPUT_HAMLETS,
            theContext,
            myHamletFields,
            QgsWkbTypes.Point,
            myDemLayer.crs(),
        )
        if myHamletSink is None:
            raise QgsProcessingException(self.tr("Could not create satellite hamlets layer."))

        for myHam in myRes.mSatelliteHamlets:
            myGeom = QgsGeometry.fromPointXY(QgsPointXY(float(myHam.mX), float(myHam.mY)))
            myHamletSink.addFeature(
                self.makeFeature(
                    myGeom,
                    [
                        int(myHam.mHamletId),
                        int(myHam.mHouseholdId),
                        int(myHam.mFoundedYear),
                        int(myHam.mAbandonedYear) if myHam.mAbandonedYear is not None else -1,
                        1 if myHam.mIsActive else 0,
                        round(myHam.mDistanceFromMainM, 1),
                        myHam.mReason,
                    ],
                )
            )

        # 3. Optional trajectory CSV
        myCsvPath: Optional[str] = self.parameterAsFileOutput(theParameters, self.OUTPUT_TRAJECTORY_CSV, theContext)
        myOutputs = {
            self.OUTPUT_FINAL_PARCELS: myParcelDest,
            self.OUTPUT_HAMLETS: myHamletDest,
        }
        if myCsvPath and myRes.mTrajectory:
            myDictRows = [y.toDict() for y in myRes.mTrajectory]
            with open(myCsvPath, "w", newline="", encoding="utf-8") as myFile:
                myWriter = csv.DictWriter(myFile, fieldnames=list(myDictRows[0].keys()))
                myWriter.writeheader()
                myWriter.writerows(myDictRows)
            myOutputs[self.OUTPUT_TRAJECTORY_CSV] = myCsvPath

        myLast = myRes.mTrajectory[-1]
        theFeedback.pushInfo(self.tr(myRes.mSummaryNote))
        myOutputs.update({
            "FINAL_POP": int(myLast.mPopulation),
            "FINAL_HOUSEHOLDS": int(myLast.mHouseholdCount),
            "FINAL_CULTIVATED_HA": round(myLast.mCultivatedHa, 2),
            "FINAL_SOIL_N": round(myLast.mMeanSoilNKgHa, 2),
            "FINAL_PRESTIGE_GINI": round(myLast.mPrestigeGini, 3),
            "ACTIVE_HAMLETS": int(myLast.mActiveHamlets),
            "ABANDONED_HAMLETS": int(myLast.mAbandonedHamlets),
            "FINAL_VULNERABLE_EDGE_KM": round(myLast.mVulnerableEdgeKm, 2),
        })
        attachLayerStyle(self, theContext, myParcelDest, LaLayerStyles.applyPatchworkParcelsStyle)
        attachLayerStyle(self, theContext, myHamletDest, LaLayerStyles.applyHamletsStyle)
        theFeedback.setProgress(100)
        return myOutputs
