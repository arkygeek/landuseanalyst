"""
lalandscapetask.py — QgsTask wrapper for generating & styling Stage 2–4 maps.

Runs spatial patchwork tessellation (Stage 2), micro-infrastructure routing
(Stage 3), or multi-year agentic landscape simulation (Stage 4) on a worker
thread and adds styled vector/raster layers into the ``"Agentic Landscape"``
legend group on the main thread.
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QVariant, pyqtSignal
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsTask,
    QgsVectorLayer,
)

from la.gui.lalayerstyles import LaLayerStyles
from la.lib.laagentic import normalizeFieldLayoutRegime
from la.lib.laagronomy import classifyCropGroup, isLegumeCrop
from la.lib.lacatchment import LaCatchmentResults, SearchStatus
from la.lib.lautils import LaUtils

if TYPE_CHECKING:  # pragma: no cover
    from la.lib.lamodel import LaModel


AGENTIC_GROUP_NAME = "Agentic Landscape"


@dataclass
class LaLandscapeInputs:
    """Runtime inputs for :class:`LaLandscapeTask`."""

    stage: str                          # "patchwork" | "infrastructure" | "simulation"
    demLayerId: str
    commonCropLayerId: Optional[str] = None
    commonGrazingLayerId: Optional[str] = None
    windowPixels: Optional[int] = None
    parcelStyleMode: str = "state"
    simYears: int = 60
    simAnnualGrowthRate: float = 0.025
    simSatelliteRadiusKm: float = 0.90
    seed: int = 42


class LaLandscapeTask(QgsTask):
    """
    Background runner for Stages 2–4 spatial map generation from the QGIS dock.

    All QGIS project/registry reads happen on the main thread inside ``__init__``.
    Pure GDAL/NumPy simulation runs in ``run()`` off the UI thread, and memory/raster
    layers are instantiated, added to ``QgsProject``, and styled in ``finished()``.
    """

    completed = pyqtSignal(str, dict)
    failed = pyqtSignal(str)

    def __init__(
        self,
        theModel: "LaModel",
        theInputs: LaLandscapeInputs,
        theLastCatchmentResults: Optional[LaCatchmentResults] = None,
    ) -> None:
        myTitles = {
            "patchwork": "Landuse Analyst — Patchwork Parcels",
            "infrastructure": "Landuse Analyst — Canals, Footpaths & Droveways",
            "simulation": "Landuse Analyst — Agentic Simulation",
        }
        super().__init__(myTitles.get(theInputs.stage, "Landuse Analyst — Landscape"), QgsTask.CanCancel)
        self.mInputs = theInputs
        self.mErrorText: Optional[str] = None
        self._mScratchDir: str = self._buildScratchDir()

        # Main-thread snapshot of raster paths and CRS
        myProject = QgsProject.instance()
        myDemLayer = myProject.mapLayer(theInputs.demLayerId) if theInputs.demLayerId else None
        self._mDemPath: Optional[str] = myDemLayer.source() if isinstance(myDemLayer, QgsRasterLayer) else None
        self._mDemCrsWkt: str = (
            myDemLayer.crs().toWkt()
            if isinstance(myDemLayer, QgsRasterLayer) and myDemLayer.crs().isValid()
            else ""
        )
        myCropLayer = myProject.mapLayer(theInputs.commonCropLayerId) if theInputs.commonCropLayerId else None
        self._mCommonCropPath: Optional[str] = (
            myCropLayer.source() if isinstance(myCropLayer, QgsRasterLayer) else None
        )
        myGrazingLayer = myProject.mapLayer(theInputs.commonGrazingLayerId) if theInputs.commonGrazingLayerId else None
        self._mCommonGrazingPath: Optional[str] = (
            myGrazingLayer.source() if isinstance(myGrazingLayer, QgsRasterLayer) else None
        )

        # Main-thread snapshot of model / diet state (never read LaUtils in run())
        self._mScenarioName: str = str(getattr(theModel, "mName", "") or getattr(theModel, "name", "") or "scenario")
        self._mPeriod: str = str(getattr(theModel, "mPeriod", "") or getattr(theModel, "period", "") or "")
        self._mSettlementXY: Tuple[float, float] = (
            float(getattr(theModel, "mEasting", getattr(theModel, "easting", 0.0)) or 0.0),
            float(getattr(theModel, "mNorthing", getattr(theModel, "northing", 0.0)) or 0.0),
        )
        self._mPopulation: int = max(10, int(getattr(theModel, "mPopulation", 120) or 120))
        self._mHouseholdSize: float = max(2.0, min(20.0, float(getattr(theModel, "mHouseholdSize", 6.0) or 6.0)))
        self._mHouseholdCount: int = max(1, int(round(self._mPopulation / self._mHouseholdSize)))
        self._mTargetParcelHa: float = max(0.05, float(getattr(theModel, "mTargetParcelHa", 0.75) or 0.75))
        self._mRegime: str = normalizeFieldLayoutRegime(
            str(getattr(theModel, "mFieldLayoutRegime", "scattered") or "scattered")
        )
        self._mDistanceGradedParcels: bool = bool(getattr(theModel, "mDistanceGradedParcels", False))
        self._mConfinementStrategy: str = str(
            getattr(theModel, "mConfinementStrategy", "night_folding") or "night_folding"
        )
        myDivRaw = getattr(theModel, "mDungDiversionPct", 50.0)
        self._mDungDiversionPct: float = float(50.0 if myDivRaw is None else myDivRaw)
        myManuring = getattr(theModel, "mManuringResult", None)
        self._mManureNKgPerFallowHa: Optional[float] = (
            float(myManuring.mNetManureNKgPerFallowHa)
            if myManuring is not None and getattr(myManuring, "mFallowHa", 0.0) > 0.0
            else None
        )
        self._mInnerHaloNKgPerHa: float = (
            float(myManuring.mInnerHaloNKgPerHa)
            if myManuring is not None
            else 0.0
        )
        self._mSoilPhysicalYieldMult: float = (
            float(myManuring.mSoilPhysicalYieldMult)
            if myManuring is not None
            else 1.0
        )

        (
            self._mCropShares,
            self._mTotalCropHa,
            self._mFallowFraction,
            self._mPerennialFraction,
            self._mLegumeShare,
        ) = self._snapshotAgronomy(theModel)

        self._mCatchmentCropPaths: List[str] = self._snapshotCatchmentCropPaths(
            theModel, theLastCatchmentResults
        )

        # Worker outputs populated by run()
        self._mWindowGeoTransform: Optional[tuple] = None
        self._mWindowProjection: str = ""
        self._mPatchworkResult = None
        self._mInfraResult = None
        self._mSimResult = None
        self._mTrafficRasterPath: Optional[str] = None

    # ------------------------------------------------------------------
    # Main-thread snapshotting helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _snapshotAgronomy(theModel) -> Tuple[Optional[Dict[str, float]], float, float, Optional[float], float]:
        myCropTargets = getattr(theModel, "mAreaTargetsCropsMap", {}) or {}
        if not myCropTargets:
            return None, 0.0, 0.50, None, 0.15

        mySownMap = getattr(theModel, "mAreaTargetsCropsSownMap", {}) or {}
        myFallowMap = getattr(theModel, "mAreaTargetsCropsFallowMap", {}) or {}
        myCropShares: Dict[str, float] = {}
        myTotalCropHa = 0.0
        myAnnualSownHa = 0.0
        myAnnualFallowHa = 0.0
        myPerennialHa = 0.0
        myLegumeHa = 0.0

        for myGuid, myTotVal in myCropTargets.items():
            myTotHa = float(myTotVal or 0.0)
            myCrop = LaUtils.getCrop(myGuid)
            myName = myCrop.name if myCrop is not None and myCrop.name else str(myGuid)
            mySown = float(mySownMap.get(myGuid, myTotHa) or 0.0)
            myFallow = float(myFallowMap.get(myGuid, max(0.0, myTotHa - mySown)) or 0.0)
            myTotalCropHa += myTotHa
            if mySown > 0.0:
                myCropShares[myName] = myCropShares.get(myName, 0.0) + mySown
            if classifyCropGroup(myName) == "perennial":
                myPerennialHa += myTotHa
            else:
                myAnnualSownHa += mySown
                myAnnualFallowHa += myFallow
                if myCrop is not None and isLegumeCrop(myCrop):
                    myLegumeHa += mySown
                elif classifyCropGroup(myName) == "legume":
                    myLegumeHa += mySown

        myFallowFrac = (
            myAnnualFallowHa / (myAnnualSownHa + myAnnualFallowHa)
            if (myAnnualSownHa + myAnnualFallowHa) > 0.0
            else 0.50
        )
        myPerennialFrac = (myPerennialHa / myTotalCropHa) if myTotalCropHa > 0.0 else None
        myLegumeShare = (myLegumeHa / myAnnualSownHa) if myAnnualSownHa > 0.0 else 0.15
        return (myCropShares or None), myTotalCropHa, myFallowFrac, myPerennialFrac, myLegumeShare

    @staticmethod
    def _snapshotCatchmentCropPaths(
        theModel,
        theResults: Optional[LaCatchmentResults],
    ) -> List[str]:
        if theResults is None:
            return []
        myCropNames = set()
        for myGuid in getattr(theModel, "mCropsMap", {}).keys():
            myCrop = LaUtils.getCrop(myGuid)
            if myCrop is not None and myCrop.name:
                myCropNames.add(myCrop.name)
        myPaths: List[str] = []
        for myItem in getattr(theResults, "items", []) or []:
            if getattr(myItem, "status", None) is not SearchStatus.Converged:
                continue
            if getattr(myItem, "category", "") == "total":
                continue
            myIsCrop = (
                myItem.kind == "crop"
                if getattr(myItem, "kind", "")
                else (myItem.itemName == "commonCrop" or myItem.itemName in myCropNames)
            )
            myPath = getattr(myItem, "outputPath", None)
            if myIsCrop and myPath and os.path.exists(myPath):
                myPaths.append(myPath)
        return myPaths

    # ------------------------------------------------------------------
    # Worker thread
    # ------------------------------------------------------------------
    def run(self) -> bool:
        from la.lib.lainfrastructure import analyzeMicroInfrastructure
        from la.lib.laparcels import _computeSlopeDegrees, tessellatePatchworkParcels
        from la.lib.laraster import _writeGeoTiff
        from la.lib.lasimulation import runAgenticSimulation

        if not self._mDemPath:
            self.mErrorText = "Select a valid DEM layer in Catchment search first."
            return False

        try:
            myDemArr, myGt, myProj = self._readWindowedDem(
                self._mDemPath,
                self._mSettlementXY,
                self.mInputs.windowPixels,
            )
            self._mWindowGeoTransform = myGt
            self._mWindowProjection = myProj
            myRows, myCols = myDemArr.shape
            myCellX = abs(float(myGt[1]))
            myCellY = abs(float(myGt[5]))
            myCellAreaHa = (myCellX * myCellY) / 10000.0
            myFinite = np.isfinite(myDemArr)

            myGrazingMask: Optional[np.ndarray] = None
            if self._mCommonGrazingPath and os.path.exists(self._mCommonGrazingPath):
                myGrazingMask = self._readAlignedMask(
                    self._mCommonGrazingPath, myRows, myCols, myGt, myProj
                )

            myStage = self.mInputs.stage
            self.setProgress(15)

            if myStage in ("patchwork", "infrastructure"):
                myCropMask = self._buildCropMask(
                    myDemArr, myFinite, myGt, myProj, myCellX, myCellY, myCellAreaHa, _computeSlopeDegrees
                )
                self.setProgress(35)
                if self.isCanceled():
                    return False

                self._mPatchworkResult = tessellatePatchworkParcels(
                    theDem=myDemArr,
                    theGeoTransform=myGt,
                    theCropMask=myCropMask,
                    theSettlementXY=self._mSettlementXY,
                    theGrazingMask=myGrazingMask,
                    theTargetParcelHa=self._mTargetParcelHa,
                    theHouseholdCount=self._mHouseholdCount,
                    theRegime=self._mRegime,
                    theCropShares=self._mCropShares,
                    theFallowFraction=self._mFallowFraction,
                    thePerennialFraction=self._mPerennialFraction,
                    theSeed=self.mInputs.seed,
                    theDistanceGradedSize=self._mDistanceGradedParcels,
                )
                self.setProgress(65)

                if myStage == "infrastructure":
                    if self.isCanceled():
                        return False
                    self._mInfraResult = analyzeMicroInfrastructure(
                        theDem=myDemArr,
                        theGeoTransform=myGt,
                        thePatchwork=self._mPatchworkResult,
                        theSettlementXY=self._mSettlementXY,
                        theGrazingMask=myGrazingMask,
                    )
                    if self._mInfraResult.mFootpathDensity is not None:
                        myTrafficPath = os.path.join(
                            self._mScratchDir, f"footpath_wear_{time.time_ns()}.tif"
                        )
                        _writeGeoTiff(
                            myTrafficPath,
                            self._mInfraResult.mFootpathDensity.astype(np.int32),
                            myGt,
                            myProj,
                            np.int32,
                            0,
                        )
                        self._mTrafficRasterPath = myTrafficPath

            elif myStage == "simulation":
                myArableMask = self._buildArableMask(
                    myDemArr, myFinite, myGt, myProj, myCellX, myCellY, _computeSlopeDegrees
                )
                self.setProgress(35)
                if self.isCanceled():
                    return False

                myPerennialShare = (
                    float(self._mPerennialFraction)
                    if self._mPerennialFraction is not None
                    else 0.10
                )
                self._mSimResult = runAgenticSimulation(
                    theDem=myDemArr,
                    theGeoTransform=myGt,
                    theArableMask=myArableMask,
                    theSettlementXY=self._mSettlementXY,
                    theGrazingMask=myGrazingMask,
                    theYears=max(1, int(self.mInputs.simYears)),
                    theInitialPopulation=self._mPopulation,
                    theAnnualGrowthRate=float(self.mInputs.simAnnualGrowthRate),
                    theHouseholdSize=self._mHouseholdSize,
                    theTargetParcelHa=self._mTargetParcelHa,
                    theRegime=self._mRegime,
                    theLegumeShare=self._mLegumeShare,
                    thePerennialShare=myPerennialShare,
                    theFallowFraction=self._mFallowFraction,
                    theSatelliteRadiusThresholdKm=float(self.mInputs.simSatelliteRadiusKm),
                    theSeed=self.mInputs.seed,
                    theConfinementStrategy=self._mConfinementStrategy,
                    theDungDiversionPct=self._mDungDiversionPct,
                    theManureNKgPerFallowHa=self._mManureNKgPerFallowHa,
                    theInnerHaloNKgPerHa=self._mInnerHaloNKgPerHa,
                    theSoilPhysicalYieldMult=self._mSoilPhysicalYieldMult,
                    theDistanceGradedParcels=self._mDistanceGradedParcels,
                )
            else:
                self.mErrorText = f"Unknown landscape stage: {myStage}"
                return False

            self.setProgress(100)
            return True
        except Exception as e:
            self.mErrorText = str(e)
            return False

    def _buildCropMask(
        self,
        theDem: np.ndarray,
        theFinite: np.ndarray,
        theGt: tuple,
        theProj: str,
        theCellX: float,
        theCellY: float,
        theCellAreaHa: float,
        theSlopeFn,
    ) -> np.ndarray:
        myRows, myCols = theDem.shape

        # Priority A: converged crop masks from the last catchment run
        if self._mCatchmentCropPaths:
            myUnion = np.zeros((myRows, myCols), dtype=bool)
            for myPath in self._mCatchmentCropPaths:
                myUnion |= self._readAlignedMask(myPath, myRows, myCols, theGt, theProj)
            myUnion &= theFinite
            if int(np.sum(myUnion)) >= 10:
                return myUnion

        # Priority B: common crop suitability raster, trimmed to diet area if needed
        myTargetHa = self._mTotalCropHa if self._mTotalCropHa > 0.0 else max(15.0, self._mPopulation * 0.4)
        if self._mCommonCropPath and os.path.exists(self._mCommonCropPath):
            mySuit = self._readAlignedMask(self._mCommonCropPath, myRows, myCols, theGt, theProj) & theFinite
            if int(np.sum(mySuit)) >= 10:
                return self._trimMaskToTarget(mySuit, theGt, myTargetHa, theCellAreaHa)

        # Priority C: slope band fallback on DEM
        mySlope = theSlopeFn(theDem, theCellX, theCellY)
        myMask = theFinite & (mySlope <= 9.0)
        if int(np.sum(myMask)) < 20:
            myMask = theFinite & (mySlope <= 15.0)
        if int(np.sum(myMask)) < 10:
            myMask = theFinite.copy()
        return self._trimMaskToTarget(myMask, theGt, max(myTargetHa, 25.0), theCellAreaHa)

    def _buildArableMask(
        self,
        theDem: np.ndarray,
        theFinite: np.ndarray,
        theGt: tuple,
        theProj: str,
        theCellX: float,
        theCellY: float,
        theSlopeFn,
    ) -> np.ndarray:
        myRows, myCols = theDem.shape
        if self._mCommonCropPath and os.path.exists(self._mCommonCropPath):
            myMask = self._readAlignedMask(self._mCommonCropPath, myRows, myCols, theGt, theProj) & theFinite
            if int(np.sum(myMask)) >= 25:
                return myMask
        mySlope = theSlopeFn(theDem, theCellX, theCellY)
        myMask = theFinite & (mySlope <= 9.0)
        if int(np.sum(myMask)) < 25:
            myMask = theFinite & (mySlope <= 15.0)
        if int(np.sum(myMask)) < 10:
            myMask = theFinite.copy()
        return myMask

    def _trimMaskToTarget(
        self,
        theMask: np.ndarray,
        theGt: tuple,
        theTargetHa: float,
        theCellAreaHa: float,
    ) -> np.ndarray:
        myCount = int(np.sum(theMask))
        if myCount == 0 or theCellAreaHa <= 0.0:
            return theMask
        myCurrentHa = myCount * theCellAreaHa
        if myCurrentHa <= theTargetHa * 1.15:
            return theMask
        myMaxCells = max(10, int(round(theTargetHa / theCellAreaHa)))
        if myMaxCells >= myCount:
            return theMask

        myRowsIdx, myColsIdx = np.nonzero(theMask)
        myXs = float(theGt[0]) + (myColsIdx + 0.5) * float(theGt[1])
        myYs = float(theGt[3]) + (myRowsIdx + 0.5) * float(theGt[5])
        myDist2 = (myXs - self._mSettlementXY[0]) ** 2 + (myYs - self._mSettlementXY[1]) ** 2
        myKeepIdx = np.argpartition(myDist2, myMaxCells - 1)[:myMaxCells]
        myTrimmed = np.zeros_like(theMask, dtype=bool)
        myTrimmed[myRowsIdx[myKeepIdx], myColsIdx[myKeepIdx]] = True
        return myTrimmed

    @staticmethod
    def _readWindowedDem(
        theDemPath: str,
        theSettlementXY: Tuple[float, float],
        theWindowPixels: Optional[int],
    ) -> Tuple[np.ndarray, tuple, str]:
        myDs = gdal.Open(theDemPath)
        if myDs is None:
            raise ValueError(f"Could not open DEM raster: {theDemPath}")
        try:
            myGt = myDs.GetGeoTransform()
            myProj = myDs.GetProjection()
            myFullCols = int(myDs.RasterXSize)
            myFullRows = int(myDs.RasterYSize)

            if theWindowPixels and int(theWindowPixels) > 0:
                myWin = max(64, min(400, int(theWindowPixels)))
            else:
                myWin = 160
            myWinW = min(myFullCols, myWin)
            myWinH = min(myFullRows, myWin)

            myColCenter = int(round((theSettlementXY[0] - float(myGt[0])) / float(myGt[1])))
            myRowCenter = int(round((theSettlementXY[1] - float(myGt[3])) / float(myGt[5])))
            myXOff = max(0, min(myFullCols - myWinW, myColCenter - myWinW // 2))
            myYOff = max(0, min(myFullRows - myWinH, myRowCenter - myWinH // 2))

            myBand = myDs.GetRasterBand(1)
            myArr = myBand.ReadAsArray(myXOff, myYOff, myWinW, myWinH).astype(np.float64)
            myNoData = myBand.GetNoDataValue()
            if myNoData is not None and not (isinstance(myNoData, float) and np.isnan(myNoData)):
                myArr[myArr == float(myNoData)] = np.nan

            myWinGt = (
                float(myGt[0]) + myXOff * float(myGt[1]),
                float(myGt[1]),
                float(myGt[2]),
                float(myGt[3]) + myYOff * float(myGt[5]),
                float(myGt[4]),
                float(myGt[5]),
            )
            return myArr, myWinGt, myProj
        finally:
            myDs = None

    @staticmethod
    def _readAlignedMask(
        thePath: str,
        theRows: int,
        theCols: int,
        theGeoTransform: tuple,
        theProjection: str,
    ) -> np.ndarray:
        myDs = gdal.Open(thePath)
        if myDs is None:
            return np.zeros((theRows, theCols), dtype=bool)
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
                myBounds = (
                    min(myMinX, myMaxX),
                    min(myMinY, myMaxY),
                    max(myMinX, myMaxX),
                    max(myMinY, myMaxY),
                )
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
                    return np.zeros((theRows, theCols), dtype=bool)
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

    # ------------------------------------------------------------------
    # Main thread (layer creation + styling)
    # ------------------------------------------------------------------
    def finished(self, theResult: bool) -> None:
        if not theResult:
            myMsg = self.mErrorText or "Landscape generation failed."
            LaUtils.debug.log(f"Landscape task failed: {myMsg}", "Error")
            self.failed.emit(myMsg)
            return

        myProject = QgsProject.instance()
        myRoot = myProject.layerTreeRoot()
        myGroup = myRoot.findGroup(AGENTIC_GROUP_NAME)
        if myGroup is None:
            myGroup = myRoot.insertGroup(0, AGENTIC_GROUP_NAME)
        myGroup.setExpanded(True)

        myCrs = QgsCoordinateReferenceSystem(self._mDemCrsWkt) if self._mDemCrsWkt else None
        myStage = self.mInputs.stage
        myStyleMode = self.mInputs.parcelStyleMode or "state"
        myLayerIds: List[str] = []
        myParcelLayerId: Optional[str] = None

        if myStage == "patchwork" and self._mPatchworkResult is not None:
            myRunGroup = myGroup.insertGroup(
                0, f"Patchwork — {self._mScenarioName} ({self._mRegime})"
            )
            myRunGroup.setExpanded(True)

            mySetLayer = self._buildSettlementLayer(myCrs)
            if mySetLayer is not None:
                myProject.addMapLayer(mySetLayer, False)
                myRunGroup.addLayer(mySetLayer)
                myLayerIds.append(mySetLayer.id())

            myParcelLayer = self._buildPatchworkVectorLayer(self._mPatchworkResult, myCrs)
            if myParcelLayer is not None:
                myProject.addMapLayer(myParcelLayer, False)
                myRunGroup.addLayer(myParcelLayer)
                LaLayerStyles.applyPatchworkParcelsStyle(myParcelLayer, myStyleMode)
                myParcelLayerId = myParcelLayer.id()
                myLayerIds.append(myParcelLayerId)

            myRes = self._mPatchworkResult
            myStats = myRes.mBoundaryStats
            mySummary = (
                f"Patchwork ready: {len(myRes.mParcels)} parcels ({myRes.mTotalCropHa:.1f} ha, "
                f"{myStats.mTotalVulnerableEdgeKm:.2f} km vulnerable edge under {myRes.mRegime})."
            )
            myMeta = {
                "stage": myStage,
                "parcelLayerId": myParcelLayerId,
                "groupName": myRunGroup.name(),
                "layerIds": myLayerIds,
                "metrics": {
                    "parcelCount": len(myRes.mParcels),
                    "totalCropHa": round(myRes.mTotalCropHa, 2),
                    "vulnerableEdgeKm": round(myStats.mTotalVulnerableEdgeKm, 2),
                },
            }

        elif myStage == "infrastructure" and self._mInfraResult is not None and self._mPatchworkResult is not None:
            myRunGroup = myGroup.insertGroup(
                0, f"Micro-Infrastructure — {self._mScenarioName} ({self._mRegime})"
            )
            myRunGroup.setExpanded(True)

            mySetLayer = self._buildSettlementLayer(myCrs)
            if mySetLayer is not None:
                myProject.addMapLayer(mySetLayer, False)
                myRunGroup.addLayer(mySetLayer)
                myLayerIds.append(mySetLayer.id())

            myCanalLayer = self._buildCanalsLayer(self._mInfraResult, myCrs)
            if myCanalLayer is not None:
                myProject.addMapLayer(myCanalLayer, False)
                myRunGroup.addLayer(myCanalLayer)
                LaLayerStyles.applyCanalsStyle(myCanalLayer)
                myLayerIds.append(myCanalLayer.id())

            myDroveLayer = self._buildDrovewaysLayer(self._mInfraResult, myCrs)
            if myDroveLayer is not None:
                myProject.addMapLayer(myDroveLayer, False)
                myRunGroup.addLayer(myDroveLayer)
                LaLayerStyles.applyDrovewaysStyle(myDroveLayer)
                myLayerIds.append(myDroveLayer.id())

            myFootLayer = self._buildFootpathsLayer(self._mInfraResult, myCrs)
            if myFootLayer is not None:
                myProject.addMapLayer(myFootLayer, False)
                myRunGroup.addLayer(myFootLayer)
                LaLayerStyles.applyFootpathsStyle(myFootLayer)
                myLayerIds.append(myFootLayer.id())

            myParcelLayer = self._buildPatchworkVectorLayer(self._mPatchworkResult, myCrs)
            if myParcelLayer is not None:
                myProject.addMapLayer(myParcelLayer, False)
                myRunGroup.addLayer(myParcelLayer)
                LaLayerStyles.applyPatchworkParcelsStyle(myParcelLayer, myStyleMode)
                myParcelLayerId = myParcelLayer.id()
                myLayerIds.append(myParcelLayerId)

            if self._mTrafficRasterPath and os.path.exists(self._mTrafficRasterPath):
                myTrafficLayer = QgsRasterLayer(self._mTrafficRasterPath, "Footpath traffic wear")
                if myTrafficLayer.isValid():
                    myProject.addMapLayer(myTrafficLayer, False)
                    myRunGroup.addLayer(myTrafficLayer)
                    LaLayerStyles.applyTrafficDensityStyle(myTrafficLayer)
                    myLayerIds.append(myTrafficLayer.id())

            myInfra = self._mInfraResult
            mySummary = (
                f"Micro-infrastructure ready: {len(myInfra.mCanals)} canal(s) "
                f"({myInfra.mIrrigatedAreaHa:.1f} ha), {len(myInfra.mFootpaths)} footpaths "
                f"({myInfra.mViticultureHighErosionCount} high-erosion), "
                f"{len(myInfra.mDroveways)} droveways ({myInfra.mTotalDrovewayConflictKm:.2f} km conflict)."
            )
            myMeta = {
                "stage": myStage,
                "parcelLayerId": myParcelLayerId,
                "groupName": myRunGroup.name(),
                "layerIds": myLayerIds,
                "metrics": {
                    "canalCount": len(myInfra.mCanals),
                    "irrigatedHa": round(myInfra.mIrrigatedAreaHa, 2),
                    "footpathCount": len(myInfra.mFootpaths),
                    "drovewayCount": len(myInfra.mDroveways),
                },
            }

        elif myStage == "simulation" and self._mSimResult is not None:
            myRunGroup = myGroup.insertGroup(
                0, f"Simulation {self.mInputs.simYears} yr — {self._mScenarioName} ({self._mRegime})"
            )
            myRunGroup.setExpanded(True)

            mySetLayer = self._buildSettlementLayer(myCrs)
            if mySetLayer is not None:
                myProject.addMapLayer(mySetLayer, False)
                myRunGroup.addLayer(mySetLayer)
                myLayerIds.append(mySetLayer.id())

            myHamletLayer = self._buildHamletsLayer(self._mSimResult, myCrs)
            if myHamletLayer is not None:
                myProject.addMapLayer(myHamletLayer, False)
                myRunGroup.addLayer(myHamletLayer)
                LaLayerStyles.applyHamletsStyle(myHamletLayer)
                myLayerIds.append(myHamletLayer.id())

            myParcelLayer = self._buildSimParcelsLayer(self._mSimResult, myCrs)
            if myParcelLayer is not None:
                myProject.addMapLayer(myParcelLayer, False)
                myRunGroup.addLayer(myParcelLayer)
                LaLayerStyles.applyPatchworkParcelsStyle(myParcelLayer, myStyleMode)
                myParcelLayerId = myParcelLayer.id()
                myLayerIds.append(myParcelLayerId)

            mySim = self._mSimResult
            myLast = mySim.mTrajectory[-1]
            mySummary = (
                f"Simulation complete ({self.mInputs.simYears} yr): pop {myLast.mPopulation:,}, "
                f"{myLast.mCultivatedHa:.1f} ha cultivated, mean soil N {myLast.mMeanSoilNKgHa:.1f} kg/ha, "
                f"{myLast.mActiveHamlets} active / {myLast.mAbandonedHamlets} abandoned hamlets."
            )
            myMeta = {
                "stage": myStage,
                "parcelLayerId": myParcelLayerId,
                "groupName": myRunGroup.name(),
                "layerIds": myLayerIds,
                "metrics": {
                    "finalPopulation": int(myLast.mPopulation),
                    "cultivatedHa": round(myLast.mCultivatedHa, 2),
                    "meanSoilNKgHa": round(myLast.mMeanSoilNKgHa, 2),
                    "activeHamlets": int(myLast.mActiveHamlets),
                    "abandonedHamlets": int(myLast.mAbandonedHamlets),
                },
            }
        else:
            self.failed.emit("Landscape generation produced no output.")
            return

        LaUtils.debug.log(mySummary, "Calculation")
        self.completed.emit(mySummary, myMeta)

    # ------------------------------------------------------------------
    # Memory vector layer builders
    # ------------------------------------------------------------------
    @staticmethod
    def _memoryUri(theGeomType: str, theCrs: Optional[QgsCoordinateReferenceSystem]) -> str:
        if theCrs is not None and theCrs.isValid():
            return f"{theGeomType}?crs={theCrs.authid() or theCrs.toWkt()}"
        return theGeomType

    @staticmethod
    def _ringToGeometry(theRings) -> QgsGeometry:
        myPolygon = [[QgsPointXY(float(x), float(y)) for x, y in myRing] for myRing in theRings]
        return QgsGeometry.fromPolygonXY(myPolygon)

    @staticmethod
    def _lineGeometry(theCoords) -> QgsGeometry:
        return QgsGeometry.fromPolylineXY([QgsPointXY(float(x), float(y)) for x, y in theCoords])

    def _buildSettlementLayer(self, theCrs) -> Optional[QgsVectorLayer]:
        myLayer = QgsVectorLayer(self._memoryUri("Point", theCrs), "Settlement", "memory")
        if not myLayer.isValid():
            return None
        myFeature = QgsFeature()
        myFeature.setGeometry(
            QgsGeometry.fromPointXY(QgsPointXY(self._mSettlementXY[0], self._mSettlementXY[1]))
        )
        myLayer.dataProvider().addFeatures([myFeature])
        myLayer.updateExtents()
        LaLayerStyles.applySettlementStyle(myLayer)
        return myLayer

    def _buildPatchworkVectorLayer(self, theResult, theCrs) -> Optional[QgsVectorLayer]:
        myLayer = QgsVectorLayer(
            self._memoryUri("MultiPolygon", theCrs), "Patchwork field parcels", "memory"
        )
        if not myLayer.isValid():
            return None
        myFields = QgsFields()
        for myName, myType in (
            ("parcel_id", QVariant.Int),
            ("household_id", QVariant.Int),
            ("tenure_tier", QVariant.String),
            ("state", QVariant.String),
            ("crop_name", QVariant.String),
            ("crop_group", QVariant.String),
            ("area_ha", QVariant.Double),
            ("dist_m", QVariant.Double),
            ("mean_elev_m", QVariant.Double),
            ("mean_slope_deg", QVariant.Double),
            ("exposed_edge_m", QVariant.Double),
        ):
            myFields.append(QgsField(myName, myType))
        myLayer.dataProvider().addAttributes(myFields)
        myLayer.updateFields()

        myFeatures = []
        for myRec in theResult.mParcels:
            myPolyList = theResult.mPolygonsByParcelId.get(myRec.mParcelId, [])
            if not myPolyList:
                continue
            myGeoms = [self._ringToGeometry(g["coordinates"]) for g in myPolyList]
            myGeom = myGeoms[0] if len(myGeoms) == 1 else QgsGeometry.collectGeometry(myGeoms)
            myGeom.convertToMultiType()
            myFeat = QgsFeature(myLayer.fields())
            myFeat.setGeometry(myGeom)
            myFeat.setAttributes([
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
            ])
            myFeatures.append(myFeat)
        myLayer.dataProvider().addFeatures(myFeatures)
        myLayer.updateExtents()
        return myLayer

    def _buildCanalsLayer(self, theInfra, theCrs) -> Optional[QgsVectorLayer]:
        myLayer = QgsVectorLayer(self._memoryUri("LineString", theCrs), "Irrigation canals", "memory")
        if not myLayer.isValid():
            return None
        myFields = QgsFields()
        for myName, myType in (
            ("canal_id", QVariant.Int),
            ("length_m", QVariant.Double),
            ("start_elev_m", QVariant.Double),
            ("end_elev_m", QVariant.Double),
            ("mean_grad", QVariant.Double),
            ("command_parcels", QVariant.Int),
            ("command_ha", QVariant.Double),
        ):
            myFields.append(QgsField(myName, myType))
        myLayer.dataProvider().addAttributes(myFields)
        myLayer.updateFields()

        myFeatures = []
        for myC in theInfra.mCanals:
            if len(myC.mCoordinates) < 2:
                continue
            myFeat = QgsFeature(myLayer.fields())
            myFeat.setGeometry(self._lineGeometry(myC.mCoordinates))
            myFeat.setAttributes([
                int(myC.mCanalId),
                round(myC.mLengthM, 2),
                round(myC.mStartElevM, 2),
                round(myC.mEndElevM, 2),
                round(myC.mMeanGradient, 5),
                len(myC.mCommandParcelIds),
                round(myC.mCommandAreaHa, 3),
            ])
            myFeatures.append(myFeat)
        myLayer.dataProvider().addFeatures(myFeatures)
        myLayer.updateExtents()
        return myLayer

    def _buildFootpathsLayer(self, theInfra, theCrs) -> Optional[QgsVectorLayer]:
        myLayer = QgsVectorLayer(self._memoryUri("LineString", theCrs), "Farmer footpaths", "memory")
        if not myLayer.isValid():
            return None
        myFields = QgsFields()
        for myName, myType in (
            ("path_id", QVariant.Int),
            ("parcel_id", QVariant.Int),
            ("household_id", QVariant.Int),
            ("crop_name", QVariant.String),
            ("crop_group", QVariant.String),
            ("length_m", QVariant.Double),
            ("cost_s", QVariant.Double),
            ("peak_traffic", QVariant.Int),
            ("interior_pct", QVariant.Double),
            ("mean_slope_deg", QVariant.Double),
            ("erosion_risk", QVariant.String),
        ):
            myFields.append(QgsField(myName, myType))
        myLayer.dataProvider().addAttributes(myFields)
        myLayer.updateFields()

        myFeatures = []
        for myF in theInfra.mFootpaths:
            if len(myF.mCoordinates) < 2:
                continue
            myFeat = QgsFeature(myLayer.fields())
            myFeat.setGeometry(self._lineGeometry(myF.mCoordinates))
            myFeat.setAttributes([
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
            ])
            myFeatures.append(myFeat)
        myLayer.dataProvider().addFeatures(myFeatures)
        myLayer.updateExtents()
        return myLayer

    def _buildDrovewaysLayer(self, theInfra, theCrs) -> Optional[QgsVectorLayer]:
        myLayer = QgsVectorLayer(self._memoryUri("LineString", theCrs), "Livestock droveways", "memory")
        if not myLayer.isValid():
            return None
        myFields = QgsFields()
        for myName, myType in (
            ("drove_id", QVariant.Int),
            ("sector_deg", QVariant.Double),
            ("length_m", QVariant.Double),
            ("cost_s", QVariant.Double),
            ("conflict_adj_m", QVariant.Double),
            ("crop_intrusion_m", QVariant.Double),
            ("peak_traffic", QVariant.Int),
        ):
            myFields.append(QgsField(myName, myType))
        myLayer.dataProvider().addAttributes(myFields)
        myLayer.updateFields()

        myFeatures = []
        for myD in theInfra.mDroveways:
            if len(myD.mCoordinates) < 2:
                continue
            myFeat = QgsFeature(myLayer.fields())
            myFeat.setGeometry(self._lineGeometry(myD.mCoordinates))
            myFeat.setAttributes([
                int(myD.mDroveId),
                round(myD.mSectorDeg, 1),
                round(myD.mLengthM, 2),
                round(myD.mCostSec, 2),
                round(myD.mConflictAdjacentM, 2),
                round(myD.mCropIntrusionM, 2),
                int(myD.mPeakTraffic),
            ])
            myFeatures.append(myFeat)
        myLayer.dataProvider().addFeatures(myFeatures)
        myLayer.updateExtents()
        return myLayer

    def _buildSimParcelsLayer(self, theSim, theCrs) -> Optional[QgsVectorLayer]:
        myLayer = QgsVectorLayer(
            self._memoryUri("MultiPolygon", theCrs), "Final multi-year parcels", "memory"
        )
        if not myLayer.isValid():
            return None
        myFields = QgsFields()
        for myName, myType in (
            ("parcel_id", QVariant.Int),
            ("household_id", QVariant.Int),
            ("generation", QVariant.Int),
            ("tenure_years", QVariant.Int),
            ("state", QVariant.String),
            ("crop_group", QVariant.String),
            ("irrigated", QVariant.Int),
            ("soil_n_kg_ha", QVariant.Double),
            ("yield_mult", QVariant.Double),
            ("area_ha", QVariant.Double),
            ("dist_m", QVariant.Double),
        ):
            myFields.append(QgsField(myName, myType))
        myLayer.dataProvider().addAttributes(myFields)
        myLayer.updateFields()

        myFeatures = []
        for mySnap in theSim.mFinalParcels:
            myPolyList = theSim.mPolygonsByParcelId.get(mySnap.mParcelId, [])
            if not myPolyList:
                continue
            myGeoms = [self._ringToGeometry(g["coordinates"]) for g in myPolyList]
            myGeom = myGeoms[0] if len(myGeoms) == 1 else QgsGeometry.collectGeometry(myGeoms)
            myGeom.convertToMultiType()
            myFeat = QgsFeature(myLayer.fields())
            myFeat.setGeometry(myGeom)
            myFeat.setAttributes([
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
            ])
            myFeatures.append(myFeat)
        myLayer.dataProvider().addFeatures(myFeatures)
        myLayer.updateExtents()
        return myLayer

    def _buildHamletsLayer(self, theSim, theCrs) -> Optional[QgsVectorLayer]:
        myLayer = QgsVectorLayer(
            self._memoryUri("Point", theCrs), "Satellite pastoral hamlets", "memory"
        )
        if not myLayer.isValid():
            return None
        myFields = QgsFields()
        for myName, myType in (
            ("hamlet_id", QVariant.Int),
            ("household_id", QVariant.Int),
            ("founded_yr", QVariant.Int),
            ("abandoned_yr", QVariant.Int),
            ("active", QVariant.Int),
            ("dist_m", QVariant.Double),
            ("reason", QVariant.String),
        ):
            myFields.append(QgsField(myName, myType))
        myLayer.dataProvider().addAttributes(myFields)
        myLayer.updateFields()

        myFeatures = []
        for myHam in theSim.mSatelliteHamlets:
            myFeat = QgsFeature(myLayer.fields())
            myFeat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(float(myHam.mX), float(myHam.mY))))
            myFeat.setAttributes([
                int(myHam.mHamletId),
                int(myHam.mHouseholdId),
                int(myHam.mFoundedYear),
                int(myHam.mAbandonedYear) if myHam.mAbandonedYear is not None else -1,
                1 if myHam.mIsActive else 0,
                round(myHam.mDistanceFromMainM, 1),
                myHam.mReason,
            ])
            myFeatures.append(myFeat)
        myLayer.dataProvider().addFeatures(myFeatures)
        myLayer.updateExtents()
        return myLayer

    @staticmethod
    def _buildScratchDir() -> str:
        try:
            from qgis.core import QgsProcessingUtils
            myBase = QgsProcessingUtils.tempFolder()
        except Exception:
            import tempfile
            myBase = tempfile.gettempdir()
        myDir = os.path.join(myBase, "landuseanalyst", f"landscape_{time.time_ns()}")
        os.makedirs(myDir, exist_ok=True)
        return myDir
