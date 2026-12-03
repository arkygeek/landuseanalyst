"""
lainfrastructure.py — Stage 3 Intra-Catchment Micro-Infrastructure Engine:
Gravity-Fed Irrigation Canals, Headland-Constrained Farmer Footpaths
(with Viticulture Trail Erosion Risk), and Livestock Droveways (no Qt;
uses ``numpy``, ``scipy``, :mod:`la.lib.laraster`, :mod:`la.lib.lapathnetwork`).

Grounded in Jorgenson thesis Ch. 5 (pp. 318, 326, fn. 5.8 prestige of
watered/desirable inner plots) and § 7.2 (p. 365: viticulture harvest trail
clearance & erosion, Gibson 2006: 78).
"""

from dataclasses import dataclass, field
import math
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from la.lib import laraster
from la.lib.laparcels import (
    LaPatchworkResult,
    STATE_FALLOW,
    STATE_OUTSIDE,
    STATE_PERENNIAL,
    STATE_SOWN,
    _computeSlopeDegrees,
)
from la.lib.lapathnetwork import _dijkstraWithPredecessors, _walkPredecessorChain


@dataclass
class LaCanalRecord:
    """Gravity-fed wadi off-take irrigation canal and its commanded parcel zone."""

    mCanalId: int
    mCoordinates: List[Tuple[float, float]]
    mElevationsM: List[float]
    mLengthM: float
    mStartElevM: float
    mEndElevM: float
    mMeanGradient: float
    mCommandParcelIds: List[int] = field(default_factory=list)
    mCommandAreaHa: float = 0.0

    def toDict(self) -> Dict:
        return {
            "canalId": int(self.mCanalId),
            "lengthM": round(self.mLengthM, 1),
            "startElevM": round(self.mStartElevM, 2),
            "endElevM": round(self.mEndElevM, 2),
            "meanGradient": round(self.mMeanGradient, 5),
            "commandParcelCount": len(self.mCommandParcelIds),
            "commandAreaHa": round(self.mCommandAreaHa, 2),
        }


@dataclass
class LaFootpathRecord:
    """Settlement-to-parcel farmer footpath preferring parcel headlands over crop interiors."""

    mPathId: int
    mTargetParcelId: int
    mHouseholdId: int
    mCropName: str
    mCropGroup: str
    mCoordinates: List[Tuple[float, float]]
    mLengthM: float
    mCostSec: float
    mPeakTraffic: int
    mInteriorCrossPct: float
    mMeanSlopeDeg: float
    mErosionRisk: str

    def toDict(self) -> Dict:
        return {
            "pathId": int(self.mPathId),
            "targetParcelId": int(self.mTargetParcelId),
            "householdId": int(self.mHouseholdId),
            "cropName": self.mCropName,
            "cropGroup": self.mCropGroup,
            "lengthM": round(self.mLengthM, 1),
            "costSec": round(self.mCostSec, 1),
            "peakTraffic": int(self.mPeakTraffic),
            "interiorCrossPct": round(self.mInteriorCrossPct, 1),
            "meanSlopeDeg": round(self.mMeanSlopeDeg, 2),
            "erosionRisk": self.mErosionRisk,
        }


@dataclass
class LaDrovewayRecord:
    """Livestock corridor routing herds from the settlement through the arable ring to outer pasture."""

    mDroveId: int
    mSectorDeg: float
    mCoordinates: List[Tuple[float, float]]
    mLengthM: float
    mCostSec: float
    mPeakTraffic: int
    mConflictAdjacentM: float
    mCropIntrusionM: float

    def toDict(self) -> Dict:
        return {
            "droveId": int(self.mDroveId),
            "sectorDeg": round(self.mSectorDeg, 1),
            "lengthM": round(self.mLengthM, 1),
            "costSec": round(self.mCostSec, 1),
            "peakTraffic": int(self.mPeakTraffic),
            "conflictAdjacentM": round(self.mConflictAdjacentM, 1),
            "cropIntrusionM": round(self.mCropIntrusionM, 1),
        }


@dataclass
class LaMicroInfrastructureResult:
    """Complete Stage 3 canal, footpath, droveway, and trail-erosion outputs."""

    mCanals: List[LaCanalRecord] = field(default_factory=list)
    mIrrigatedParcelIds: List[int] = field(default_factory=list)
    mIrrigatedAreaHa: float = 0.0
    mFootpaths: List[LaFootpathRecord] = field(default_factory=list)
    mDroveways: List[LaDrovewayRecord] = field(default_factory=list)
    mFootpathDensity: Optional[np.ndarray] = None
    mDrovewayDensity: Optional[np.ndarray] = None
    mWadiMask: Optional[np.ndarray] = None
    mMeanFootpathInteriorPct: float = 0.0
    mTotalDrovewayConflictKm: float = 0.0
    mViticultureHighErosionCount: int = 0
    mGeoTransform: tuple = ()

    def toDict(self) -> Dict:
        return {
            "canalCount": len(self.mCanals),
            "irrigatedParcelCount": len(self.mIrrigatedParcelIds),
            "irrigatedAreaHa": round(self.mIrrigatedAreaHa, 2),
            "footpathCount": len(self.mFootpaths),
            "meanFootpathInteriorPct": round(self.mMeanFootpathInteriorPct, 2),
            "drovewayCount": len(self.mDroveways),
            "totalDrovewayConflictKm": round(self.mTotalDrovewayConflictKm, 3),
            "viticultureHighErosionCount": int(self.mViticultureHighErosionCount),
            "canals": [c.toDict() for c in self.mCanals],
            "droveways": [d.toDict() for d in self.mDroveways],
        }


def _cellXY(theGeoTransform: tuple, theRow: int, theCol: int) -> Tuple[float, float]:
    return (
        float(theGeoTransform[0]) + (theCol + 0.5) * float(theGeoTransform[1]),
        float(theGeoTransform[3]) + (theRow + 0.5) * float(theGeoTransform[5]),
    )


def _snapToValidCell(
    theGeoTransform: tuple,
    theValidMask: np.ndarray,
    theXY: Tuple[float, float],
) -> Tuple[int, int]:
    """Convert ``theXY`` to pixel coordinates, clamped and snapped to nearest finite cell."""
    myRows, myCols = theValidMask.shape
    myCol = int(math.floor((float(theXY[0]) - float(theGeoTransform[0])) / float(theGeoTransform[1])))
    myRow = int(math.floor((float(theXY[1]) - float(theGeoTransform[3])) / float(theGeoTransform[5])))
    myRow = max(0, min(myRows - 1, myRow))
    myCol = max(0, min(myCols - 1, myCol))
    if theValidMask[myRow, myCol]:
        return myRow, myCol
    myVR, myVC = np.nonzero(theValidMask)
    if len(myVR) == 0:
        raise ValueError("DEM contains no finite elevation cells.")
    myIdx = int(np.argmin((myVR - myRow) ** 2 + (myVC - myCol) ** 2))
    return int(myVR[myIdx]), int(myVC[myIdx])


def _extractWadisAndCanals(
    theDem: np.ndarray,
    theGeoTransform: tuple,
    thePatchwork: LaPatchworkResult,
    theCellX: float,
    theCellY: float,
    theCellDiag: float,
    theMaxCanals: int,
    theMaxCanalGradient: float,
    theCommandDistanceM: float,
    theWadiAccumFraction: float,
) -> Tuple[np.ndarray, List[LaCanalRecord], List[int], float]:
    """Compute D8 flow accumulation wadis and trace strictly non-increasing gravity canals."""
    myRows, myCols = theDem.shape
    myValid = np.isfinite(theDem)
    myN = myRows * myCols
    myDemFlat = theDem.ravel()
    myValidFlat = myValid.ravel()

    # 1. Steepest-descent D8 receiver per finite cell
    myReceiver = np.full(myN, -1, dtype=np.int32)
    myBestDrop = np.zeros(myN, dtype=np.float64)
    myOffsets = (
        (-1, 0, theCellY), (1, 0, theCellY),
        (0, -1, theCellX), (0, 1, theCellX),
        (-1, -1, theCellDiag), (-1, 1, theCellDiag),
        (1, -1, theCellDiag), (1, 1, theCellDiag),
    )

    for dr, dc, myDist in myOffsets:
        r0 = max(0, -dr)
        r1 = min(myRows, myRows - dr)
        c0 = max(0, -dc)
        c1 = min(myCols, myCols - dc)
        nr0, nr1 = r0 + dr, r1 + dr
        nc0, nc1 = c0 + dc, c1 + dc

        mySrcIdx = (np.arange(r0, r1, dtype=np.int32)[:, None] * myCols + np.arange(c0, c1, dtype=np.int32)[None, :]).ravel()
        myDstIdx = (np.arange(nr0, nr1, dtype=np.int32)[:, None] * myCols + np.arange(nc0, nc1, dtype=np.int32)[None, :]).ravel()
        myBoth = myValidFlat[mySrcIdx] & myValidFlat[myDstIdx]
        myDrop = (myDemFlat[mySrcIdx] - myDemFlat[myDstIdx]) / myDist
        myBetter = myBoth & (myDrop > myBestDrop[mySrcIdx])
        myBestDrop[mySrcIdx[myBetter]] = myDrop[myBetter]
        myReceiver[mySrcIdx[myBetter]] = myDstIdx[myBetter]

    # Accumulate downstream in descending elevation order
    myValidIdx = np.flatnonzero(myValidFlat)
    myOrder = myValidIdx[np.argsort(-myDemFlat[myValidIdx], kind="mergesort")]
    myFlowAcc = np.ones(myN, dtype=np.int32)
    myFlowAcc[~myValidFlat] = 0
    for myCell in myOrder:
        myRec = int(myReceiver[myCell])
        if myRec >= 0:
            myFlowAcc[myRec] += myFlowAcc[myCell]

    myWadiThreshold = max(20, int(round(float(theWadiAccumFraction) * max(1, len(myValidIdx)))))
    myWadiMask = myFlowAcc.reshape(myRows, myCols) >= myWadiThreshold
    if not np.any(myWadiMask):
        # Small/synthetic DEM fallback: top 2% flow cells with accum >= 5
        myTopThresh = max(5, int(np.percentile(myFlowAcc[myValidIdx], 98)))
        myWadiMask = myFlowAcc.reshape(myRows, myCols) >= myTopThresh

    myLabelGrid = thePatchwork.mLabelGrid
    myCropBool = (myLabelGrid > 0) & myValid
    if not np.any(myCropBool) or int(theMaxCanals) <= 0:
        return myWadiMask, [], [], 0.0

    myCropElevs = theDem[myCropBool]
    myE40 = float(np.percentile(myCropElevs, 40.0))
    myE95 = float(np.percentile(myCropElevs, 95.0))
    myEMed = float(np.median(myCropElevs))

    # Distance from any crop pixel (in metres) so canals steer onto cropland
    myDistToCropM = ndimage.distance_transform_edt(~myCropBool, sampling=(theCellY, theCellX))
    myWadiR, myWadiC = np.nonzero(myWadiMask & myValid)
    myCandidateSeeds: List[Tuple[float, int, int]] = []

    for wr, wc in zip(myWadiR.tolist(), myWadiC.tolist()):
        myZ = float(theDem[wr, wc])
        myD = float(myDistToCropM[wr, wc])
        myAcc = float(myFlowAcc[wr * myCols + wc])
        if myD <= 400.0 and myE40 <= myZ <= myE95:
            myScore = myAcc / (1.0 + myD * 0.02)
            myCandidateSeeds.append((myScore, wr, wc))

    if not myCandidateSeeds:
        for wr, wc in zip(myWadiR.tolist(), myWadiC.tolist()):
            myZ = float(theDem[wr, wc])
            myD = float(myDistToCropM[wr, wc])
            myAcc = float(myFlowAcc[wr * myCols + wc])
            if myZ >= myEMed:
                myCandidateSeeds.append((myAcc / (1.0 + myD * 0.02), wr, wc))

    if not myCandidateSeeds:
        for wr, wc in zip(myWadiR.tolist(), myWadiC.tolist()):
            myD = float(myDistToCropM[wr, wc])
            myAcc = float(myFlowAcc[wr * myCols + wc])
            myCandidateSeeds.append((myAcc / (1.0 + myD * 0.02), wr, wc))

    myCandidateSeeds.sort(key=lambda item: -item[0])
    myMinSpacingM = max(3.0 * max(theCellX, theCellY), 150.0)
    myPickedSeeds: List[Tuple[int, int]] = []
    for _, wr, wc in myCandidateSeeds:
        wx, wy = _cellXY(theGeoTransform, wr, wc)
        if all(math.hypot(wx - px, wy - py) >= myMinSpacingM for px, py in (_cellXY(theGeoTransform, r, c) for r, c in myPickedSeeds)):
            myPickedSeeds.append((wr, wc))
            if len(myPickedSeeds) >= int(theMaxCanals):
                break

    myGlobalVisited = np.zeros((myRows, myCols), dtype=bool)
    myCanalMask = np.zeros((myRows, myCols), dtype=bool)
    myMaxSteps = max(myRows, myCols) * 2
    myTargetGrad = 0.008
    myParcelById = {p.mParcelId: p for p in thePatchwork.mParcels}

    myCanals: List[LaCanalRecord] = []
    myAllIrrigated: set[int] = set()

    for myStartR, myStartC in myPickedSeeds:
        myTrace: List[Tuple[int, int]] = [(myStartR, myStartC)]
        myLocalVisited = set(myTrace)
        myPrevDir: Optional[Tuple[float, float]] = None
        myCurR, myCurC = myStartR, myStartC

        for myStep in range(myMaxSteps):
            myCurZ = float(theDem[myCurR, myCurC])
            myCurCropDist = float(myDistToCropM[myCurR, myCurC])
            myBestScore = -1e18
            myBestNext: Optional[Tuple[int, int]] = None

            for dr, dc, myStepLen in myOffsets:
                nr, nc = myCurR + dr, myCurC + dc
                if not (0 <= nr < myRows and 0 <= nc < myCols):
                    continue
                if not myValid[nr, nc]:
                    continue
                if (nr, nc) in myLocalVisited or myGlobalVisited[nr, nc]:
                    continue
                myNextZ = float(theDem[nr, nc])
                # Strict gravity constraint: water cannot flow uphill
                if myNextZ > myCurZ:
                    continue
                myGrad = (myCurZ - myNextZ) / myStepLen
                if myGrad > theMaxCanalGradient:
                    continue

                myNextCropDist = float(myDistToCropM[nr, nc])
                # Early exit penalty: don't wander far away from cropland once traced
                if myStep >= 4 and not myCropBool[nr, nc] and myNextCropDist > theCommandDistanceM * 1.5 and myNextCropDist > myCurCropDist:
                    continue

                myScore = 0.0
                if myCropBool[nr, nc]:
                    myScore += 2.0
                elif myNextCropDist < myCurCropDist:
                    myScore += 1.0
                else:
                    myScore -= 0.8

                # Prefer gentle contour-following grade (~0.8%) without scour
                myScore += 1.2 - min(1.2, abs(myGrad - myTargetGrad) * 60.0)
                if myPrevDir is not None:
                    myNorm = math.hypot(dr, dc)
                    myDot = (dr * myPrevDir[0] + dc * myPrevDir[1]) / myNorm
                    myScore += 0.6 * myDot
                # Encourage off-take diversion out of main wadi bed after initial tap
                if myStep >= 1 and myWadiMask[nr, nc]:
                    myScore -= 1.5

                if myScore > myBestScore:
                    myBestScore = myScore
                    myBestNext = (nr, nc)

            if myBestNext is None:
                break
            myNextR, myNextC = myBestNext
            myNorm = math.hypot(myNextR - myCurR, myNextC - myCurC)
            myPrevDir = ((myNextR - myCurR) / myNorm, (myNextC - myCurC) / myNorm)
            myCurR, myCurC = myNextR, myNextC
            myTrace.append((myCurR, myCurC))
            myLocalVisited.add((myCurR, myCurC))

        if len(myTrace) < 3:
            continue

        for tr, tc in myTrace:
            myGlobalVisited[tr, tc] = True
            myCanalMask[tr, tc] = True

        myCoords = [_cellXY(theGeoTransform, tr, tc) for tr, tc in myTrace]
        myElevs = [float(theDem[tr, tc]) for tr, tc in myTrace]
        myLengthM = sum(
            math.hypot(x1 - x0, y1 - y0)
            for (x0, y0), (x1, y1) in zip(myCoords, myCoords[1:])
        )
        myStartElev = myElevs[0]
        myEndElev = myElevs[-1]
        myMeanGrad = ((myStartElev - myEndElev) / myLengthM) if myLengthM > 0.0 else 0.0

        # Command zone: parcels intersected directly OR downslope within command distance
        myIntersected = {
            int(myLabelGrid[tr, tc])
            for tr, tc in myTrace
            if myLabelGrid[tr, tc] > 0
        }
        myCanalTree = cKDTree(np.asarray(myCoords, dtype=np.float64))
        myParcelPts = np.asarray([(p.mCentroidX, p.mCentroidY) for p in thePatchwork.mParcels], dtype=np.float64)
        myDists, myNearestIdx = myCanalTree.query(myParcelPts)

        myCommandIds: List[int] = []
        for myParcel, myDist, myVIdx in zip(thePatchwork.mParcels, myDists, myNearestIdx):
            if myParcel.mParcelId in myIntersected or (
                float(myDist) <= float(theCommandDistanceM)
                and myParcel.mMeanElevM <= myElevs[int(myVIdx)] + 0.5
            ):
                myCommandIds.append(myParcel.mParcelId)
                myAllIrrigated.add(myParcel.mParcelId)

        myCmdHa = sum(myParcelById[pid].mAreaHa for pid in myCommandIds if pid in myParcelById)
        myCanals.append(
            LaCanalRecord(
                mCanalId=len(myCanals) + 1,
                mCoordinates=myCoords,
                mElevationsM=myElevs,
                mLengthM=myLengthM,
                mStartElevM=myStartElev,
                mEndElevM=myEndElev,
                mMeanGradient=myMeanGrad,
                mCommandParcelIds=myCommandIds,
                mCommandAreaHa=myCmdHa,
            )
        )

    myIrrigatedList = sorted(myAllIrrigated)
    myIrrigatedHa = sum(myParcelById[pid].mAreaHa for pid in myIrrigatedList if pid in myParcelById)
    return myWadiMask, myCanals, myIrrigatedList, myIrrigatedHa


def _computeHeadlandMask(theLabelGrid: np.ndarray) -> np.ndarray:
    """Boolean mask of crop boundary/headland pixels bordering a different label or edge."""
    myRows, myCols = theLabelGrid.shape
    myCrop = theLabelGrid > 0
    myHeadland = np.zeros((myRows, myCols), dtype=bool)
    if myCols > 1:
        myDiffH = theLabelGrid[:, :-1] != theLabelGrid[:, 1:]
        myHeadland[:, :-1] |= myCrop[:, :-1] & myDiffH
        myHeadland[:, 1:] |= myCrop[:, 1:] & myDiffH
    if myRows > 1:
        myDiffV = theLabelGrid[:-1, :] != theLabelGrid[1:, :]
        myHeadland[:-1, :] |= myCrop[:-1, :] & myDiffV
        myHeadland[1:, :] |= myCrop[1:, :] & myDiffV
    myHeadland[:, 0] |= myCrop[:, 0]
    myHeadland[:, -1] |= myCrop[:, -1]
    myHeadland[0, :] |= myCrop[0, :]
    myHeadland[-1, :] |= myCrop[-1, :]
    return myHeadland


def _nearestCellPerParcel(
    theLabelGrid: np.ndarray,
    theValidMask: np.ndarray,
    theGeoTransform: tuple,
    theParcels,
) -> Dict[int, int]:
    """Map each parcel ID to its nearest valid flat cell index to the parcel centroid."""
    myRows, myCols = theLabelGrid.shape
    myCropR, myCropC = np.nonzero((theLabelGrid > 0) & theValidMask)
    myLabels = theLabelGrid[myCropR, myCropC]
    myCentroids = {p.mParcelId: (p.mCentroidX, p.mCentroidY) for p in theParcels}
    myBestDist: Dict[int, float] = {}
    myTargetIdx: Dict[int, int] = {}

    myXAll = float(theGeoTransform[0]) + (myCropC + 0.5) * float(theGeoTransform[1])
    myYAll = float(theGeoTransform[3]) + (myCropR + 0.5) * float(theGeoTransform[5])

    for r, c, pid, x, y in zip(myCropR.tolist(), myCropC.tolist(), myLabels.tolist(), myXAll.tolist(), myYAll.tolist()):
        myCenter = myCentroids.get(pid)
        if myCenter is None:
            continue
        myD2 = (x - myCenter[0]) ** 2 + (y - myCenter[1]) ** 2
        if pid not in myBestDist or myD2 < myBestDist[pid]:
            myBestDist[pid] = myD2
            myTargetIdx[pid] = r * myCols + c
    return myTargetIdx


def _buildBaseToblerGraph(
    theDem: np.ndarray,
    theValidMask: np.ndarray,
    theCellX: float,
    theCellY: float,
    theCellDiag: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[Tuple[int, int], float]]:
    """Build directed 8-neighbor finite Tobler edges and an edge-cost lookup dict."""
    myCleanDem = theDem.copy()
    if not np.all(theValidMask):
        myCleanDem[~theValidMask] = float(np.nanmedian(theDem[theValidMask]))
    myRowsIdx, myColsIdx, myCosts = laraster._toblerEdges(myCleanDem, theCellX, theCellY, theCellDiag)
    myValidFlat = theValidMask.ravel()
    myKeep = myValidFlat[myRowsIdx] & myValidFlat[myColsIdx] & np.isfinite(myCosts)
    myR = myRowsIdx[myKeep]
    myC = myColsIdx[myKeep]
    myW = myCosts[myKeep]
    myLookup: Dict[Tuple[int, int], float] = {
        (int(u), int(v)): float(w)
        for u, v, w in zip(myR.tolist(), myC.tolist(), myW.tolist())
    }
    return myR, myC, myW, myLookup


def _pathGeometryStats(
    thePathFlat: List[int],
    theCols: int,
    theGeoTransform: tuple,
    theBaseLookup: Dict[Tuple[int, int], float],
) -> Tuple[List[Tuple[float, float]], float, float]:
    """Return ``(coords, lengthM, unpenalizedCostSec)`` along a flat-index path."""
    myCoords = [_cellXY(theGeoTransform, idx // theCols, idx % theCols) for idx in thePathFlat]
    myLenM = sum(
        math.hypot(x1 - x0, y1 - y0)
        for (x0, y0), (x1, y1) in zip(myCoords, myCoords[1:])
    )
    myCostS = sum(
        theBaseLookup.get((u, v), 0.0)
        for u, v in zip(thePathFlat, thePathFlat[1:])
    )
    return myCoords, myLenM, myCostS


def _buildFarmerFootpaths(
    theGeoTransform: tuple,
    thePatchwork: LaPatchworkResult,
    theSlopeDeg: np.ndarray,
    theValidMask: np.ndarray,
    theHeadlandMask: np.ndarray,
    theSeedIdx: int,
    theRowsIdx: np.ndarray,
    theColsIdx: np.ndarray,
    theBaseCosts: np.ndarray,
    theBaseLookup: Dict[Tuple[int, int], float],
    theSownInteriorPenalty: float,
) -> Tuple[List[LaFootpathRecord], np.ndarray, float, int]:
    """Route headland-preferring farmer footpaths from settlement to every field parcel."""
    myRows, myCols = thePatchwork.mLabelGrid.shape
    myStateGrid = thePatchwork.mStateGrid
    mySownInterior = (myStateGrid == STATE_SOWN) & (~theHeadlandMask)
    myPerenInterior = (myStateGrid == STATE_PERENNIAL) & (~theHeadlandMask)

    myMult = np.ones((myRows, myCols), dtype=np.float64)
    myPenalty = max(1.0, float(theSownInteriorPenalty))
    myMult[mySownInterior] = myPenalty
    myMult[myPerenInterior] = max(1.0, myPenalty * 0.90)

    myWeighted = theBaseCosts * myMult.ravel()[theColsIdx]
    _, myPred = _dijkstraWithPredecessors(theRowsIdx, theColsIdx, myWeighted, myRows * myCols, theSeedIdx)

    myTargetByPid = _nearestCellPerParcel(
        thePatchwork.mLabelGrid, theValidMask, theGeoTransform, thePatchwork.mParcels
    )
    myDensity = np.zeros((myRows, myCols), dtype=np.int32)
    myInteriorBool = (mySownInterior | myPerenInterior).ravel()
    mySlopeFlat = theSlopeDeg.ravel()

    myRawPaths: List[Tuple[object, List[int]]] = []
    for myParcel in thePatchwork.mParcels:
        myDstIdx = myTargetByPid.get(myParcel.mParcelId)
        if myDstIdx is None:
            continue
        myPath = _walkPredecessorChain(myPred, theSeedIdx, myDstIdx)
        if not myPath:
            continue
        myArr = np.asarray(myPath, dtype=np.int64)
        np.add.at(myDensity.ravel(), myArr, 1)
        myRawPaths.append((myParcel, myPath))

    myDensityFlat = myDensity.ravel()
    myFootpaths: List[LaFootpathRecord] = []
    myHighVitiCount = 0

    for myParcel, myPath in myRawPaths:
        myCoords, myLenM, myCostS = _pathGeometryStats(myPath, myCols, theGeoTransform, theBaseLookup)
        myArr = np.asarray(myPath, dtype=np.int64)
        myPeakTraffic = int(np.max(myDensityFlat[myArr]))
        myInteriorPct = 100.0 * float(np.mean(myInteriorBool[myArr]))
        myMeanSlope = float(np.mean(mySlopeFlat[myArr]))

        if myParcel.mCropGroup == "perennial" and myMeanSlope >= 5.0 and (myPeakTraffic >= 3 or myMeanSlope >= 8.0):
            myRisk = "High"
            myHighVitiCount += 1
        elif (myParcel.mCropGroup == "perennial" and myMeanSlope >= 3.0) or myMeanSlope >= 6.0 or myPeakTraffic >= 8:
            myRisk = "Moderate"
        else:
            myRisk = "Low"

        myFootpaths.append(
            LaFootpathRecord(
                mPathId=len(myFootpaths) + 1,
                mTargetParcelId=myParcel.mParcelId,
                mHouseholdId=myParcel.mHouseholdId,
                mCropName=myParcel.mCropName,
                mCropGroup=myParcel.mCropGroup,
                mCoordinates=myCoords,
                mLengthM=myLenM,
                mCostSec=myCostS,
                mPeakTraffic=myPeakTraffic,
                mInteriorCrossPct=myInteriorPct,
                mMeanSlopeDeg=myMeanSlope,
                mErosionRisk=myRisk,
            )
        )

    myMeanInt = (
        sum(fp.mInteriorCrossPct for fp in myFootpaths) / len(myFootpaths)
        if myFootpaths
        else 0.0
    )
    return myFootpaths, myDensity, myMeanInt, myHighVitiCount


def _buildLivestockDroveways(
    theGeoTransform: tuple,
    thePatchwork: LaPatchworkResult,
    theValidMask: np.ndarray,
    theHeadlandMask: np.ndarray,
    theGrazingMask: Optional[np.ndarray],
    theSettlementXY: Tuple[float, float],
    theSeedIdx: int,
    theRowsIdx: np.ndarray,
    theColsIdx: np.ndarray,
    theBaseCosts: np.ndarray,
    theBaseLookup: Dict[Tuple[int, int], float],
    theHerdCropPenalty: float,
    theDrovewaySectors: int,
) -> Tuple[List[LaDrovewayRecord], np.ndarray, float]:
    """Route livestock droveways through fallow/open edges to outer pastures."""
    myRows, myCols = thePatchwork.mLabelGrid.shape
    myStateGrid = thePatchwork.mStateGrid
    myPenalty = max(1.0, float(theHerdCropPenalty))

    # Vulnerable-crop mask and 4-neighbor buffer so herds prefer fallow/open clearance
    myVulnGrid = (myStateGrid == STATE_SOWN) | (myStateGrid == STATE_PERENNIAL)
    myAdjToVuln = ndimage.binary_dilation(
        myVulnGrid,
        structure=np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=bool),
    ) & (~myVulnGrid)
    myVulnFlat = myVulnGrid.ravel()
    myAdjFlat = myAdjToVuln.ravel()

    myMult = np.ones((myRows, myCols), dtype=np.float64)
    myMult[myAdjToVuln] = 2.5
    myMult[(myStateGrid == STATE_SOWN) & (~theHeadlandMask)] = myPenalty
    myMult[(myStateGrid == STATE_SOWN) & theHeadlandMask] = max(1.0, myPenalty * 0.50)
    myMult[(myStateGrid == STATE_PERENNIAL) & (~theHeadlandMask)] = myPenalty * 1.20
    myMult[(myStateGrid == STATE_PERENNIAL) & theHeadlandMask] = max(1.0, myPenalty * 0.60)

    myWeighted = theBaseCosts * myMult.ravel()[theColsIdx]
    myDists, myPred = _dijkstraWithPredecessors(theRowsIdx, theColsIdx, myWeighted, myRows * myCols, theSeedIdx)

    myCropBool = thePatchwork.mLabelGrid > 0
    if theGrazingMask is not None:
        myGrazeBool = np.asarray(theGrazingMask, dtype=bool) & (~myCropBool) & theValidMask
    else:
        myGrazeBool = (myStateGrid == STATE_OUTSIDE) & theValidMask

    mySX, mySY = float(theSettlementXY[0]), float(theSettlementXY[1])
    myCellX = abs(float(theGeoTransform[1]))
    myCellY = abs(float(theGeoTransform[5]))

    myMaxCropDistM = max((p.mDistanceM for p in thePatchwork.mParcels), default=0.0)
    myMinTargetDistM = max(2.0 * max(myCellX, myCellY), 0.35 * myMaxCropDistM)

    myGR, myGC = np.nonzero(myGrazeBool)
    if len(myGR) == 0 or int(theDrovewaySectors) <= 0:
        return [], np.zeros((myRows, myCols), dtype=np.int32), 0.0

    myGX = float(theGeoTransform[0]) + (myGC + 0.5) * float(theGeoTransform[1])
    myGY = float(theGeoTransform[3]) + (myGR + 0.5) * float(theGeoTransform[5])
    myGDist = np.hypot(myGX - mySX, myGY - mySY)
    myGAngle = np.arctan2(myGY - mySY, myGX - mySX) % (2.0 * math.pi)
    myGFlat = myGR * myCols + myGC
    myReachable = np.isfinite(myDists[myGFlat])

    mySectors = max(1, int(theDrovewaySectors))
    mySectorWidth = (2.0 * math.pi) / mySectors
    mySectorTargets: List[Tuple[float, int]] = []

    for mySecIdx in range(mySectors):
        myA0 = mySecIdx * mySectorWidth
        myA1 = (mySecIdx + 1) * mySectorWidth
        myInSec = myReachable & (myGAngle >= myA0) & (myGAngle < myA1) & (myGFlat != theSeedIdx)
        if not np.any(myInSec):
            continue
        myFar = myInSec & (myGDist >= myMinTargetDistM)
        myPoolMask = myFar if np.any(myFar) else myInSec
        myPoolIndices = np.flatnonzero(myPoolMask)
        myPoolDists = myGDist[myPoolIndices]
        # Target slightly past median grazing distance in this angular sector
        myWantDist = float(np.percentile(myPoolDists, 65.0))
        myPickLocal = int(myPoolIndices[int(np.argmin(np.abs(myPoolDists - myWantDist)))])
        mySectorDeg = ((myA0 + myA1) * 0.5) * (180.0 / math.pi)
        mySectorTargets.append((mySectorDeg, int(myGFlat[myPickLocal])))

    myDensity = np.zeros((myRows, myCols), dtype=np.int32)
    myRawDroveways: List[Tuple[float, List[int]]] = []
    for mySecDeg, myTargetIdx in mySectorTargets:
        myPath = _walkPredecessorChain(myPred, theSeedIdx, myTargetIdx)
        if len(myPath) < 2:
            continue
        np.add.at(myDensity.ravel(), np.asarray(myPath, dtype=np.int64), 1)
        myRawDroveways.append((mySecDeg, myPath))

    myDensityFlat = myDensity.ravel()
    myDroveways: List[LaDrovewayRecord] = []
    myTotalConflictM = 0.0

    for mySecDeg, myPath in myRawDroveways:
        myCoords, myLenM, myCostS = _pathGeometryStats(myPath, myCols, theGeoTransform, theBaseLookup)
        myIntrusionM = 0.0
        myAdjacentM = 0.0
        for (x0, y0), (x1, y1), dstFlat in zip(myCoords, myCoords[1:], myPath[1:]):
            myStepM = math.hypot(x1 - x0, y1 - y0)
            if myVulnFlat[dstFlat]:
                myIntrusionM += myStepM
            elif myAdjFlat[dstFlat]:
                myAdjacentM += myStepM
        myTotalConflictM += myIntrusionM + myAdjacentM
        myPeakTraffic = int(np.max(myDensityFlat[np.asarray(myPath, dtype=np.int64)]))

        myDroveways.append(
            LaDrovewayRecord(
                mDroveId=len(myDroveways) + 1,
                mSectorDeg=mySecDeg,
                mCoordinates=myCoords,
                mLengthM=myLenM,
                mCostSec=myCostS,
                mPeakTraffic=myPeakTraffic,
                mConflictAdjacentM=myAdjacentM,
                mCropIntrusionM=myIntrusionM,
            )
        )

    return myDroveways, myDensity, myTotalConflictM / 1000.0


def analyzeMicroInfrastructure(
    theDem: np.ndarray,
    theGeoTransform: tuple,
    thePatchwork: LaPatchworkResult,
    theSettlementXY: Tuple[float, float],
    theGrazingMask: Optional[np.ndarray] = None,
    theMaxCanals: int = 3,
    theMaxCanalGradient: float = 0.035,
    theCommandDistanceM: float = 120.0,
    theWadiAccumFraction: float = 0.012,
    theSownInteriorPenalty: float = 4.0,
    theHerdCropPenalty: float = 50.0,
    theDrovewaySectors: int = 6,
) -> LaMicroInfrastructureResult:
    """
    Generate intra-catchment micro-infrastructure over a Stage 2 parcel mosaic:
    gravity-fed wadi off-take canals, headland-constrained farmer footpaths with
    viticulture erosion flags, and low-conflict livestock droveways.
    """
    myDem = np.asarray(theDem, dtype=np.float64)
    if thePatchwork.mLabelGrid is None or thePatchwork.mStateGrid is None:
        raise ValueError("Patchwork result must contain label and state grids.")
    if myDem.shape != thePatchwork.mLabelGrid.shape:
        raise ValueError(f"DEM shape {myDem.shape} does not match patchwork grid {thePatchwork.mLabelGrid.shape}.")

    myValidMask = np.isfinite(myDem)
    myRows, myCols = myDem.shape
    myCellX = abs(float(theGeoTransform[1]))
    myCellY = abs(float(theGeoTransform[5]))
    myCellDiag = math.hypot(myCellX, myCellY)
    mySlopeDeg = _computeSlopeDegrees(myDem, myCellX, myCellY)

    myWadiMask, myCanals, myIrrigatedIds, myIrrigatedHa = _extractWadisAndCanals(
        theDem=myDem,
        theGeoTransform=theGeoTransform,
        thePatchwork=thePatchwork,
        theCellX=myCellX,
        theCellY=myCellY,
        theCellDiag=myCellDiag,
        theMaxCanals=theMaxCanals,
        theMaxCanalGradient=theMaxCanalGradient,
        theCommandDistanceM=theCommandDistanceM,
        theWadiAccumFraction=theWadiAccumFraction,
    )

    mySeedR, mySeedC = _snapToValidCell(theGeoTransform, myValidMask, theSettlementXY)
    mySeedIdx = mySeedR * myCols + mySeedC
    myHeadlandMask = _computeHeadlandMask(thePatchwork.mLabelGrid)
    myRowsIdx, myColsIdx, myBaseCosts, myBaseLookup = _buildBaseToblerGraph(
        myDem, myValidMask, myCellX, myCellY, myCellDiag
    )

    myFootpaths, myFootpathDensity, myMeanIntPct, myHighVitiCount = _buildFarmerFootpaths(
        theGeoTransform=theGeoTransform,
        thePatchwork=thePatchwork,
        theSlopeDeg=mySlopeDeg,
        theValidMask=myValidMask,
        theHeadlandMask=myHeadlandMask,
        theSeedIdx=mySeedIdx,
        theRowsIdx=myRowsIdx,
        theColsIdx=myColsIdx,
        theBaseCosts=myBaseCosts,
        theBaseLookup=myBaseLookup,
        theSownInteriorPenalty=theSownInteriorPenalty,
    )

    myDroveways, myDrovewayDensity, myConflictKm = _buildLivestockDroveways(
        theGeoTransform=theGeoTransform,
        thePatchwork=thePatchwork,
        theValidMask=myValidMask,
        theHeadlandMask=myHeadlandMask,
        theGrazingMask=theGrazingMask,
        theSettlementXY=theSettlementXY,
        theSeedIdx=mySeedIdx,
        theRowsIdx=myRowsIdx,
        theColsIdx=myColsIdx,
        theBaseCosts=myBaseCosts,
        theBaseLookup=myBaseLookup,
        theHerdCropPenalty=theHerdCropPenalty,
        theDrovewaySectors=theDrovewaySectors,
    )

    return LaMicroInfrastructureResult(
        mCanals=myCanals,
        mIrrigatedParcelIds=myIrrigatedIds,
        mIrrigatedAreaHa=myIrrigatedHa,
        mFootpaths=myFootpaths,
        mDroveways=myDroveways,
        mFootpathDensity=myFootpathDensity,
        mDrovewayDensity=myDrovewayDensity,
        mWadiMask=myWadiMask,
        mMeanFootpathInteriorPct=myMeanIntPct,
        mTotalDrovewayConflictKm=myConflictKm,
        mViticultureHighErosionCount=myHighVitiCount,
        mGeoTransform=tuple(theGeoTransform),
    )
