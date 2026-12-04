"""
laparcels.py — Stage 2 Spatial DEM Patchwork Parcel Tessellation & Exact
Boundary Conflict Analyzer (no Qt; uses ``numpy``, ``scipy``, ``osgeo``).

Subdivides a converged cropland suitability/catchment mask over a DEM into
contour- and slope-aligned manageable field parcels, assigns household tenure
ownership under three testable regimes (``scattered``, ``generational``,
``block_fallow``), separates fixed perennials (olives, grapes) from rotating
annual sown vs. fallow plots, polygonises every parcel via
:func:`la.lib.laxtent.polygoniseLabels`, and measures exact pixel-edge
crop–herd conflict perimeters ("Life Without Barbed Wire").
"""

from dataclasses import dataclass, field
import math
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from la.lib.laagentic import normalizeFieldLayoutRegime
from la.lib.laagronomy import classifyCropGroup
from la.lib.laxtent import polygoniseLabels

# State raster encoding (uint8)
STATE_OUTSIDE = 0
STATE_SOWN = 1
STATE_FALLOW = 2
STATE_PERENNIAL = 3

STATE_NAMES: Dict[int, str] = {
    STATE_OUTSIDE: "outside",
    STATE_SOWN: "sown",
    STATE_FALLOW: "fallow",
    STATE_PERENNIAL: "perennial",
}


@dataclass
class LaParcelRecord:
    """Attribute record for one tessellated intra-catchment field parcel."""

    mParcelId: int
    mHouseholdId: int
    mTenureTier: str
    mState: str
    mCropName: str
    mCropGroup: str
    mAreaHa: float
    mCentroidX: float
    mCentroidY: float
    mDistanceM: float
    mMeanElevM: float
    mMeanSlopeDeg: float
    mExposedEdgeM: float = 0.0

    def toDict(self) -> Dict:
        return {
            "parcelId": int(self.mParcelId),
            "householdId": int(self.mHouseholdId),
            "tenureTier": self.mTenureTier,
            "state": self.mState,
            "cropName": self.mCropName,
            "cropGroup": self.mCropGroup,
            "areaHa": round(self.mAreaHa, 3),
            "centroidX": round(self.mCentroidX, 2),
            "centroidY": round(self.mCentroidY, 2),
            "distanceM": round(self.mDistanceM, 1),
            "meanElevM": round(self.mMeanElevM, 2),
            "meanSlopeDeg": round(self.mMeanSlopeDeg, 2),
            "exposedEdgeM": round(self.mExposedEdgeM, 1),
        }


@dataclass
class LaBoundaryConflictStats:
    """Exact pixel-edge interface lengths (km) across crop states and grazing."""

    mSownToFallowEdgeKm: float = 0.0
    mSownToGrazingEdgeKm: float = 0.0
    mPerennialExposedEdgeKm: float = 0.0
    mTotalVulnerableEdgeKm: float = 0.0
    mSownInternalEdgeKm: float = 0.0

    def toDict(self) -> Dict:
        return {
            "sownToFallowEdgeKm": round(self.mSownToFallowEdgeKm, 3),
            "sownToGrazingEdgeKm": round(self.mSownToGrazingEdgeKm, 3),
            "perennialExposedEdgeKm": round(self.mPerennialExposedEdgeKm, 3),
            "totalVulnerableEdgeKm": round(self.mTotalVulnerableEdgeKm, 3),
            "sownInternalEdgeKm": round(self.mSownInternalEdgeKm, 3),
        }


@dataclass
class LaPatchworkResult:
    """Complete Stage 2 spatial parcel tessellation and conflict output."""

    mRegime: str
    mTargetParcelHa: float
    mHouseholdCount: int
    mTotalCropHa: float
    mSownHa: float
    mFallowHa: float
    mPerennialHa: float
    mParcels: List[LaParcelRecord] = field(default_factory=list)
    mBoundaryStats: LaBoundaryConflictStats = field(default_factory=LaBoundaryConflictStats)
    mLabelGrid: Optional[np.ndarray] = None
    mStateGrid: Optional[np.ndarray] = None
    mPolygonsByParcelId: Dict[int, List[dict]] = field(default_factory=dict)
    mGeoTransform: tuple = ()

    def toDict(self) -> Dict:
        return {
            "regime": self.mRegime,
            "targetParcelHa": round(self.mTargetParcelHa, 3),
            "householdCount": int(self.mHouseholdCount),
            "parcelCount": len(self.mParcels),
            "totalCropHa": round(self.mTotalCropHa, 2),
            "sownHa": round(self.mSownHa, 2),
            "fallowHa": round(self.mFallowHa, 2),
            "perennialHa": round(self.mPerennialHa, 2),
            "boundaryStats": self.mBoundaryStats.toDict(),
            "parcels": [p.toDict() for p in self.mParcels],
        }


def _computeSlopeDegrees(theDem: np.ndarray, theCellX: float, theCellY: float) -> np.ndarray:
    """Compute slope in degrees matching ``laraster.slopeFromDem`` while tolerating NaNs."""
    myValid = np.isfinite(theDem)
    myFilled = theDem.copy()
    if not np.all(myValid):
        myMedian = float(np.nanmedian(theDem)) if np.any(myValid) else 0.0
        myFilled[~myValid] = myMedian
    myDzDy, myDzDx = np.gradient(myFilled, theCellY, theCellX)
    return np.degrees(np.arctan(np.sqrt(myDzDy ** 2 + myDzDx ** 2)))


def _chooseInitialSeeds(
    theRows: np.ndarray,
    theCols: np.ndarray,
    theParcelCount: int,
    theRng: np.random.Generator,
    theDensityWeights: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Pick ``theParcelCount`` spatially stratified seed indices into ``theRows``/``theCols``."""
    myTotal = len(theRows)
    if theParcelCount >= myTotal:
        return np.arange(myTotal, dtype=np.int64)

    myBinSize = max(1.0, math.sqrt(myTotal / float(theParcelCount)))
    myGridR = np.floor((theRows - theRows.min()) / myBinSize).astype(np.int64)
    myGridC = np.floor((theCols - theCols.min()) / myBinSize).astype(np.int64)
    # Sort pixels by coarse grid band + small random jitter so stride sampling covers 2-D space
    myJitter = theRng.random(myTotal)
    myOrder = np.lexsort((myJitter, myGridC, myGridR))
    if theDensityWeights is None:
        mySampleIdx = np.unique(np.round(np.linspace(0, myTotal - 1, theParcelCount)).astype(np.int64))
        myChosen = myOrder[mySampleIdx]
    else:
        myW = np.maximum(1e-6, np.asarray(theDensityWeights, dtype=np.float64)[myOrder])
        myCum = np.cumsum(myW)
        myTargets = (np.arange(theParcelCount, dtype=np.float64) + 0.5) * (myCum[-1] / float(theParcelCount))
        mySampleIdx = np.unique(np.clip(np.searchsorted(myCum, myTargets), 0, myTotal - 1).astype(np.int64))
        myChosen = myOrder[mySampleIdx]

    if len(myChosen) < theParcelCount:
        myMask = np.ones(myTotal, dtype=bool)
        myMask[myChosen] = False
        myPool = np.flatnonzero(myMask)
        myExtra = theRng.choice(myPool, size=theParcelCount - len(myChosen), replace=False)
        myChosen = np.concatenate([myChosen, myExtra])
    return myChosen


def _enforceContiguity(theLabelGrid: np.ndarray) -> np.ndarray:
    """
    Split disconnected 4-connected parcel fragments so every parcel ID is contiguous.

    Smaller fragments touching another crop parcel merge into their modal neighbor;
    isolated island fragments receive a fresh parcel ID.
    """
    myGrid = theLabelGrid.copy()
    myRows, myCols = myGrid.shape
    mySlices = ndimage.find_objects(myGrid)
    myNextId = len(mySlices) + 1
    myStructure = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.int32)

    for myPid, mySlice in enumerate(mySlices, start=1):
        if mySlice is None:
            continue
        mySub = myGrid[mySlice] == myPid
        myComp, myNum = ndimage.label(mySub, structure=myStructure)
        if myNum <= 1:
            continue

        myCompSizes = np.bincount(myComp.ravel())[1:]
        myKeepComp = int(np.argmax(myCompSizes)) + 1
        myR0, myR1 = mySlice[0].start, mySlice[0].stop
        myC0, myC1 = mySlice[1].start, mySlice[1].stop

        for myCid in range(1, myNum + 1):
            if myCid == myKeepComp:
                continue
            myFragR, myFragC = np.where(myComp == myCid)
            myAbsR = myFragR + myR0
            myAbsC = myFragC + myC0

            # Collect 4-adjacent labels different from 0 and myPid
            myNeighborLabels: List[int] = []
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr = myAbsR + dr
                nc = myAbsC + dc
                myIn = (nr >= 0) & (nr < myRows) & (nc >= 0) & (nc < myCols)
                if np.any(myIn):
                    myVals = myGrid[nr[myIn], nc[myIn]]
                    myOther = myVals[(myVals > 0) & (myVals != myPid)]
                    if len(myOther):
                        myNeighborLabels.extend(myOther.tolist())

            if myNeighborLabels:
                myCounts = np.bincount(np.asarray(myNeighborLabels, dtype=np.int64))
                myTargetId = int(np.argmax(myCounts))
            else:
                myTargetId = myNextId
                myNextId += 1
            myGrid[myAbsR, myAbsC] = myTargetId

    # Re-index densely 1..M
    myUnique = np.unique(myGrid)
    myUnique = myUnique[myUnique > 0]
    myRemap = np.zeros(int(myGrid.max()) + 1, dtype=np.int32)
    myRemap[myUnique] = np.arange(1, len(myUnique) + 1, dtype=np.int32)
    return myRemap[myGrid]


def _assignCropNames(
    theParcelIds: List[int],
    theParcelAreas: Dict[int, float],
    theShareWeights: Dict[str, float],
    theDefaultName: str,
) -> Dict[int, str]:
    """Assign crop names to parcel IDs proportionally to ``theShareWeights`` by area."""
    if not theParcelIds:
        return {}
    myPositive = [(k, float(v)) for k, v in theShareWeights.items() if float(v) > 0.0]
    if not myPositive:
        return {pid: theDefaultName for pid in theParcelIds}

    myTotalShare = sum(v for _, v in myPositive)
    myTotalArea = sum(theParcelAreas[pid] for pid in theParcelIds)
    myTargets = {k: (v / myTotalShare) * myTotalArea for k, v in myPositive}
    myRunning = {k: 0.0 for k, _ in myPositive}
    myResult: Dict[int, str] = {}

    # Largest remaining fractional deficit gets the next parcel
    for pid in theParcelIds:
        myArea = theParcelAreas[pid]
        myPick = max(
            myTargets.keys(),
            key=lambda name: (myTargets[name] - myRunning[name]) / max(myTargets[name], 1e-9),
        )
        myResult[pid] = myPick
        myRunning[myPick] += myArea
    return myResult


def _sortAnnualByBearingGap(
    theAnnualIds: List[int],
    theCentroids: Dict[int, Tuple[float, float]],
    theSettlementXY: Tuple[float, float],
) -> List[int]:
    """Sort parcels cyclically by bearing starting just after the largest angular gap."""
    if len(theAnnualIds) <= 2:
        return list(theAnnualIds)
    mySX, mySY = theSettlementXY
    myPairs = []
    for pid in theAnnualIds:
        cx, cy = theCentroids[pid]
        myAngle = math.atan2(cy - mySY, cx - mySX) % (2.0 * math.pi)
        myPairs.append((myAngle, pid))
    myPairs.sort(key=lambda item: item[0])

    # Largest angular gap keeps contiguous fallow/sown sectors separated across open edges
    myBestGap = -1.0
    myStartIdx = 0
    myN = len(myPairs)
    for idx in range(myN):
        a0 = myPairs[idx][0]
        a1 = myPairs[(idx + 1) % myN][0]
        myGap = (a1 - a0) % (2.0 * math.pi)
        if myGap > myBestGap:
            myBestGap = myGap
            myStartIdx = (idx + 1) % myN

    return [myPairs[(myStartIdx + i) % myN][1] for i in range(myN)]


def tessellatePatchworkParcels(
    theDem: np.ndarray,
    theGeoTransform: tuple,
    theCropMask: np.ndarray,
    theSettlementXY: Tuple[float, float],
    theGrazingMask: Optional[np.ndarray] = None,
    theTargetParcelHa: float = 0.75,
    theHouseholdCount: int = 20,
    theRegime: str = "scattered",
    theCropShares: Optional[Dict[str, float]] = None,
    theFallowFraction: float = 0.50,
    thePerennialFraction: Optional[float] = None,
    thePerennialMinSlopeDeg: float = 4.0,
    theContourWeight: float = 0.35,
    theSeed: int = 42,
    theDistanceGradedSize: bool = False,
) -> LaPatchworkResult:
    """
    Subdivide a cropland mask on a DEM into contour-aligned manageable parcels,
    assign household tenure ownership and crop/fallow states, polygonise all
    parcels, and compute exact pixel-edge crop–herd conflict perimeters.
    """
    myDem = np.asarray(theDem, dtype=np.float64)
    myMaskArr = np.asarray(theCropMask, dtype=bool)
    if myDem.shape != myMaskArr.shape:
        raise ValueError(f"DEM shape {myDem.shape} does not match crop mask shape {myMaskArr.shape}.")

    myCropBool = myMaskArr & np.isfinite(myDem)
    myCropPixels = int(np.sum(myCropBool))
    if myCropPixels == 0:
        raise ValueError("Crop mask contains no valid DEM cells.")

    myRegime = normalizeFieldLayoutRegime(theRegime)
    myCellX = abs(float(theGeoTransform[1]))
    myCellY = abs(float(theGeoTransform[5]))
    myCellAreaHa = (myCellX * myCellY) / 10000.0
    myTotalCropHa = myCropPixels * myCellAreaHa
    myTargetHa = max(0.05, float(theTargetParcelHa))
    myHouseholdCount = max(1, int(theHouseholdCount))
    myFallowFrac = max(0.0, min(0.95, float(theFallowFraction)))

    mySlopeDeg = _computeSlopeDegrees(myDem, myCellX, myCellY)
    myRows, myCols = np.nonzero(myCropBool)
    myXCoords = float(theGeoTransform[0]) + (myCols + 0.5) * float(theGeoTransform[1])
    myYCoords = float(theGeoTransform[3]) + (myRows + 0.5) * float(theGeoTransform[5])
    mySX, mySY = float(theSettlementXY[0]), float(theSettlementXY[1])
    myDistM = np.hypot(myXCoords - mySX, myYCoords - mySY)
    myElevVals = myDem[myRows, myCols]
    mySlopeVals = mySlopeDeg[myRows, myCols]

    # 1. Contour-aligned SLIC-style spatial clustering
    myRng = np.random.default_rng(int(theSeed))
    myDensityWeights = None
    if theDistanceGradedSize:
        # Halstead (2014) / Styring et al. (2017): small inner garden plots (~0.35x)
        # near the settlement grading smoothly to larger outer ard fields (~1.35x).
        myScale = np.where(
            myDistM <= 400.0,
            0.35,
            np.where(myDistM >= 750.0, 1.35, 0.35 + (myDistM - 400.0) / 350.0),
        )
        myDensityWeights = 1.0 / myScale
        myExpectedParcels = int(round(float(np.sum(myCellAreaHa / np.maximum(myCellAreaHa, myTargetHa * myScale)))))
        myParcelCount = max(1, min(myCropPixels, myExpectedParcels))
    else:
        myParcelCount = max(1, min(myCropPixels, int(round(myTotalCropHa / myTargetHa))))
    mySeedIdx = _chooseInitialSeeds(myRows, myCols, myParcelCount, myRng, theDensityWeights=myDensityWeights)

    myParcelRadiusM = math.sqrt(myTargetHa * 10000.0 / math.pi)
    myElevStd = max(float(np.std(myElevVals)), 1.0)
    mySlopeStd = max(float(np.std(mySlopeVals)), 1.0)
    myWZ = float(theContourWeight) * myParcelRadiusM * 1.4 / myElevStd
    myWS = float(theContourWeight) * myParcelRadiusM * 0.5 / mySlopeStd

    myFeatures = np.column_stack([
        myXCoords,
        myYCoords,
        myElevVals * myWZ,
        mySlopeVals * myWS,
    ])
    myCentroidsFeat = myFeatures[mySeedIdx].copy()

    myAssign = np.zeros(myCropPixels, dtype=np.int32)
    for _ in range(3):
        myTree = cKDTree(myCentroidsFeat)
        _, myAssign = myTree.query(myFeatures)
        myCounts = np.bincount(myAssign, minlength=len(myCentroidsFeat))
        myNonEmpty = np.flatnonzero(myCounts > 0)
        if len(myNonEmpty) == 0:
            break
        myNewCentroids = np.zeros((len(myNonEmpty), 4), dtype=np.float64)
        for myDim in range(4):
            mySum = np.bincount(myAssign, weights=myFeatures[:, myDim], minlength=len(myCentroidsFeat))
            myNewCentroids[:, myDim] = mySum[myNonEmpty] / myCounts[myNonEmpty]
        myCentroidsFeat = myNewCentroids

    _, myDenseAssign = np.unique(myAssign, return_inverse=True)
    myLabelGrid = np.zeros(myDem.shape, dtype=np.int32)
    myLabelGrid[myRows, myCols] = myDenseAssign.astype(np.int32) + 1
    myLabelGrid = _enforceContiguity(myLabelGrid)

    # 2. Vectorized parcel stats after contiguity cleanup
    myFinalLabels = myLabelGrid[myRows, myCols]
    myMaxPid = int(myFinalLabels.max())
    myPixCounts = np.bincount(myFinalLabels, minlength=myMaxPid + 1)
    mySumX = np.bincount(myFinalLabels, weights=myXCoords, minlength=myMaxPid + 1)
    mySumY = np.bincount(myFinalLabels, weights=myYCoords, minlength=myMaxPid + 1)
    mySumDist = np.bincount(myFinalLabels, weights=myDistM, minlength=myMaxPid + 1)
    mySumElev = np.bincount(myFinalLabels, weights=myElevVals, minlength=myMaxPid + 1)
    mySumSlope = np.bincount(myFinalLabels, weights=mySlopeVals, minlength=myMaxPid + 1)

    myParcelIds = [pid for pid in range(1, myMaxPid + 1) if myPixCounts[pid] > 0]
    myAreas: Dict[int, float] = {}
    myCentroidsXY: Dict[int, Tuple[float, float]] = {}
    myMeanDists: Dict[int, float] = {}
    myMeanElevs: Dict[int, float] = {}
    myMeanSlopes: Dict[int, float] = {}

    for pid in myParcelIds:
        myCnt = float(myPixCounts[pid])
        myAreas[pid] = myCnt * myCellAreaHa
        myCentroidsXY[pid] = (float(mySumX[pid] / myCnt), float(mySumY[pid] / myCnt))
        myMeanDists[pid] = float(mySumDist[pid] / myCnt)
        myMeanElevs[pid] = float(mySumElev[pid] / myCnt)
        myMeanSlopes[pid] = float(mySumSlope[pid] / myCnt)

    # 3. Perennial vs. annual allocation (perennials prefer steeper arable slopes)
    myAnnualShares: Dict[str, float] = {}
    myPerennialShares: Dict[str, float] = {}
    for myCropName, myShare in (theCropShares or {}).items():
        if float(myShare or 0.0) <= 0.0:
            continue
        if classifyCropGroup(myCropName) == "perennial":
            myPerennialShares[myCropName] = float(myShare)
        else:
            myAnnualShares[myCropName] = float(myShare)

    if thePerennialFraction is not None:
        myPerennialFrac = max(0.0, min(0.95, float(thePerennialFraction)))
    elif theCropShares:
        myTotShare = sum(myAnnualShares.values()) + sum(myPerennialShares.values())
        myPerennialFrac = (sum(myPerennialShares.values()) / myTotShare) if myTotShare > 0.0 else 0.0
    else:
        myPerennialFrac = 0.05

    myTargetPerennialHa = myPerennialFrac * myTotalCropHa
    myPerennialCandidates = sorted(
        myParcelIds,
        key=lambda pid: (
            0 if myMeanSlopes[pid] >= thePerennialMinSlopeDeg else 1,
            -myMeanSlopes[pid],
            myMeanDists[pid],
            pid,
        ),
    )

    myStateByPid: Dict[int, str] = {}
    myPerennialIds: List[int] = []
    myCumPerennialHa = 0.0
    for pid in myPerennialCandidates:
        if myTargetPerennialHa <= 0.0:
            break
        myArea = myAreas[pid]
        if myCumPerennialHa == 0.0 or (myCumPerennialHa + 0.5 * myArea) <= myTargetPerennialHa:
            myStateByPid[pid] = "perennial"
            myPerennialIds.append(pid)
            myCumPerennialHa += myArea
        if myCumPerennialHa >= myTargetPerennialHa:
            break

    myAnnualIds = [pid for pid in myParcelIds if pid not in myStateByPid]

    # 4. Sown vs. Fallow allocation by tenure/layout regime
    myAnnualAreaHa = sum(myAreas[pid] for pid in myAnnualIds)
    myTargetFallowHa = myFallowFrac * myAnnualAreaHa
    myFallowIds: List[int] = []
    mySownIds: List[int] = []

    if myAnnualIds:
        if myRegime == "block_fallow":
            myOrdered = _sortAnnualByBearingGap(myAnnualIds, myCentroidsXY, (mySX, mySY))
        elif myRegime == "generational":
            # Three concentric distance rings, each split into two angular wedges with phase offset
            myByDist = sorted(myAnnualIds, key=lambda pid: (myMeanDists[pid], pid))
            myRingCount = 3 if len(myByDist) >= 6 else 1
            myRings = np.array_split(np.asarray(myByDist, dtype=np.int64), myRingCount)
            myOrdered = []
            for myRingIdx, myRingArr in enumerate(myRings):
                myRingList = [int(x) for x in myRingArr]
                mySXRing, mySYRing = mySX, mySY
                mySortedRing = _sortAnnualByBearingGap(myRingList, myCentroidsXY, (mySXRing, mySYRing))
                # Rotate middle ring half a turn so ring boundaries separate sown & fallow cleanly
                myShift = (len(mySortedRing) // 2) if (myRingIdx % 2 == 1 and len(mySortedRing) > 2) else 0
                myRotated = mySortedRing[myShift:] + mySortedRing[:myShift]
                # Interleave halves per ring in round-robin by ring so global fallow cap applies across all 3 rings
                myRingArrSplit = myRotated
                myOrdered.append(myRingArrSplit)
            # Re-pack ring-by-ring so each ring receives its proportional share of fallow first
            myFallowSet = set()
            for myRingList in myOrdered:
                myRingArea = sum(myAreas[p] for p in myRingList)
                myRingTarget = myFallowFrac * myRingArea
                myCum = 0.0
                for pid in myRingList:
                    if myTargetFallowHa > 0.0 and (myCum + 0.5 * myAreas[pid]) <= myRingTarget:
                        myFallowSet.add(pid)
                        myCum += myAreas[pid]
            for pid in myAnnualIds:
                if pid in myFallowSet:
                    myStateByPid[pid] = "fallow"
                    myFallowIds.append(pid)
                else:
                    myStateByPid[pid] = "sown"
                    mySownIds.append(pid)
            myOrdered = []
        else:
            # Scattered patchwork strips
            myShuffled = np.asarray(myAnnualIds, dtype=np.int64)
            myRng.shuffle(myShuffled)
            myOrdered = [int(x) for x in myShuffled]

        if myOrdered:
            myCumFallow = 0.0
            for pid in myOrdered:
                if myTargetFallowHa > 0.0 and (myCumFallow + 0.5 * myAreas[pid]) <= myTargetFallowHa:
                    myStateByPid[pid] = "fallow"
                    myFallowIds.append(pid)
                    myCumFallow += myAreas[pid]
                else:
                    myStateByPid[pid] = "sown"
                    mySownIds.append(pid)

    # 5. Crop names & household tenure ownership
    myDefaultAnnual = {"Emmer": 0.55, "Barley": 0.30, "Lentils": 0.15}
    mySownCrops = _assignCropNames(mySownIds, myAreas, myAnnualShares or myDefaultAnnual, "Emmer")
    myPerennialCrops = _assignCropNames(myPerennialIds, myAreas, myPerennialShares or {"Olives": 1.0}, "Olives")

    myCropByPid: Dict[int, str] = {}
    myGroupByPid: Dict[int, str] = {}
    for pid in mySownIds:
        myName = mySownCrops[pid]
        myCropByPid[pid] = myName
        myGroupByPid[pid] = classifyCropGroup(myName)
    for pid in myPerennialIds:
        myName = myPerennialCrops[pid]
        myCropByPid[pid] = myName
        myGroupByPid[pid] = classifyCropGroup(myName)
    for pid in myFallowIds:
        myCropByPid[pid] = "Fallow"
        myGroupByPid[pid] = "fallow"

    myHouseholdByPid: Dict[int, int] = {}
    myTenureByPid: Dict[int, str] = {}

    if myRegime == "generational":
        myByDist = sorted(myParcelIds, key=lambda pid: (myMeanDists[pid], pid))
        if myHouseholdCount == 1:
            for pid in myByDist:
                myHouseholdByPid[pid] = 1
                myTenureByPid[pid] = "founding"
        elif myHouseholdCount == 2:
            mySplit = len(myByDist) // 2
            for idx, pid in enumerate(myByDist):
                myHouseholdByPid[pid] = 1 if idx < mySplit else 2
                myTenureByPid[pid] = "founding" if idx < mySplit else "young"
        else:
            myNFound = max(1, int(round(0.30 * myHouseholdCount)))
            myNEst = max(1, int(round(0.40 * myHouseholdCount)))
            if myNFound + myNEst >= myHouseholdCount:
                myNEst = max(1, myHouseholdCount - myNFound - 1)
            myFoundHH = list(range(1, myNFound + 1))
            myEstHH = list(range(myNFound + 1, myNFound + myNEst + 1))
            myYoungHH = list(range(myNFound + myNEst + 1, myHouseholdCount + 1))

            myCut1 = int(round(0.30 * len(myByDist)))
            myCut2 = int(round(0.70 * len(myByDist)))
            myCut1 = max(1, min(len(myByDist) - 2, myCut1)) if len(myByDist) >= 3 else 1
            myCut2 = max(myCut1 + 1, min(len(myByDist) - 1, myCut2)) if len(myByDist) >= 3 else len(myByDist)

            for idx, pid in enumerate(myByDist):
                if idx < myCut1:
                    myHouseholdByPid[pid] = myFoundHH[idx % len(myFoundHH)]
                    myTenureByPid[pid] = "founding"
                elif idx < myCut2:
                    myHouseholdByPid[pid] = myEstHH[(idx - myCut1) % len(myEstHH)]
                    myTenureByPid[pid] = "established"
                else:
                    myHouseholdByPid[pid] = myYoungHH[(idx - myCut2) % len(myYoungHH)]
                    myTenureByPid[pid] = "young"
    elif myRegime == "block_fallow":
        for myGroupList in (mySownIds, myFallowIds, myPerennialIds):
            mySortedGroup = sorted(myGroupList, key=lambda pid: (myMeanDists[pid], pid))
            for idx, pid in enumerate(mySortedGroup):
                myHouseholdByPid[pid] = (idx % myHouseholdCount) + 1
                myTenureByPid[pid] = "shared_musha"
    else:
        myBySlope = sorted(myParcelIds, key=lambda pid: (round(myMeanSlopes[pid], 1), myMeanDists[pid], pid))
        for idx, pid in enumerate(myBySlope):
            myHouseholdByPid[pid] = (idx % myHouseholdCount) + 1
            myTenureByPid[pid] = "dispersed"

    # 6. Exact pixel-edge conflict computation
    myStateCodeLut = np.zeros(myMaxPid + 1, dtype=np.uint8)
    for pid, st in myStateByPid.items():
        myStateCodeLut[pid] = (
            STATE_SOWN if st == "sown" else (STATE_FALLOW if st == "fallow" else STATE_PERENNIAL)
        )
    myStateGrid = myStateCodeLut[myLabelGrid]

    if theGrazingMask is not None:
        myGrazingBool = np.asarray(theGrazingMask, dtype=bool) & (~myCropBool)
    else:
        myGrazingBool = ~myCropBool

    mySownToFallowM = 0.0
    mySownToGrazingM = 0.0
    myPerennialExposedM = 0.0
    mySownInternalM = 0.0
    myExposedByPid = np.zeros(myMaxPid + 1, dtype=np.float64)

    def _accumulateEdges(
        theSA: np.ndarray,
        theSB: np.ndarray,
        theLA: np.ndarray,
        theLB: np.ndarray,
        theGA: np.ndarray,
        theGB: np.ndarray,
        theEdgeLenM: float,
    ) -> None:
        nonlocal mySownToFallowM, mySownToGrazingM, myPerennialExposedM, mySownInternalM

        mySF = ((theSA == STATE_SOWN) & (theSB == STATE_FALLOW)) | ((theSA == STATE_FALLOW) & (theSB == STATE_SOWN))
        if np.any(mySF):
            mySownToFallowM += float(np.sum(mySF)) * theEdgeLenM
            myPids = np.where(theSA[mySF] == STATE_SOWN, theLA[mySF], theLB[mySF])
            np.add.at(myExposedByPid, myPids, theEdgeLenM)

        mySG = ((theSA == STATE_SOWN) & (theSB == STATE_OUTSIDE) & theGB) | (
            (theSB == STATE_SOWN) & (theSA == STATE_OUTSIDE) & theGA
        )
        if np.any(mySG):
            mySownToGrazingM += float(np.sum(mySG)) * theEdgeLenM
            myPids = np.where(theSA[mySG] == STATE_SOWN, theLA[mySG], theLB[mySG])
            np.add.at(myExposedByPid, myPids, theEdgeLenM)

        myPA = (theSA == STATE_PERENNIAL) & (((theSB == STATE_OUTSIDE) & theGB) | (theSB == STATE_FALLOW))
        myPB = (theSB == STATE_PERENNIAL) & (((theSA == STATE_OUTSIDE) & theGA) | (theSA == STATE_FALLOW))
        if np.any(myPA):
            myPerennialExposedM += float(np.sum(myPA)) * theEdgeLenM
            np.add.at(myExposedByPid, theLA[myPA], theEdgeLenM)
        if np.any(myPB):
            myPerennialExposedM += float(np.sum(myPB)) * theEdgeLenM
            np.add.at(myExposedByPid, theLB[myPB], theEdgeLenM)

        myFG = ((theSA == STATE_FALLOW) & (theSB == STATE_OUTSIDE) & theGB) | (
            (theSB == STATE_FALLOW) & (theSA == STATE_OUTSIDE) & theGA
        )
        if np.any(myFG):
            myPids = np.where(theSA[myFG] == STATE_FALLOW, theLA[myFG], theLB[myFG])
            np.add.at(myExposedByPid, myPids, theEdgeLenM)

        mySI = (theSA == STATE_SOWN) & (theSB == STATE_SOWN) & (theLA != theLB)
        if np.any(mySI):
            mySownInternalM += float(np.sum(mySI)) * theEdgeLenM

    # Horizontal neighbors (left <-> right, shared edge = myCellY)
    if myLabelGrid.shape[1] > 1:
        _accumulateEdges(
            myStateGrid[:, :-1],
            myStateGrid[:, 1:],
            myLabelGrid[:, :-1],
            myLabelGrid[:, 1:],
            myGrazingBool[:, :-1],
            myGrazingBool[:, 1:],
            myCellY,
        )
    # Vertical neighbors (top <-> bottom, shared edge = myCellX)
    if myLabelGrid.shape[0] > 1:
        _accumulateEdges(
            myStateGrid[:-1, :],
            myStateGrid[1:, :],
            myLabelGrid[:-1, :],
            myLabelGrid[1:, :],
            myGrazingBool[:-1, :],
            myGrazingBool[1:, :],
            myCellX,
        )

    # Outer raster border edges when no separate grazing mask restricts exterior grazing
    if theGrazingMask is None:
        for myBorderState, myBorderLbl, myLen in (
            (myStateGrid[:, 0], myLabelGrid[:, 0], myCellY),
            (myStateGrid[:, -1], myLabelGrid[:, -1], myCellY),
            (myStateGrid[0, :], myLabelGrid[0, :], myCellX),
            (myStateGrid[-1, :], myLabelGrid[-1, :], myCellX),
        ):
            myBS = myBorderState == STATE_SOWN
            if np.any(myBS):
                mySownToGrazingM += float(np.sum(myBS)) * myLen
                np.add.at(myExposedByPid, myBorderLbl[myBS], myLen)
            myBP = myBorderState == STATE_PERENNIAL
            if np.any(myBP):
                myPerennialExposedM += float(np.sum(myBP)) * myLen
                np.add.at(myExposedByPid, myBorderLbl[myBP], myLen)
            myBF = myBorderState == STATE_FALLOW
            if np.any(myBF):
                np.add.at(myExposedByPid, myBorderLbl[myBF], myLen)

    mySownToFallowKm = mySownToFallowM / 1000.0
    mySownToGrazingKm = mySownToGrazingM / 1000.0
    myPerennialExposedKm = myPerennialExposedM / 1000.0
    myBoundaryStats = LaBoundaryConflictStats(
        mSownToFallowEdgeKm=mySownToFallowKm,
        mSownToGrazingEdgeKm=mySownToGrazingKm,
        mPerennialExposedEdgeKm=myPerennialExposedKm,
        mTotalVulnerableEdgeKm=mySownToFallowKm + mySownToGrazingKm + myPerennialExposedKm,
        mSownInternalEdgeKm=mySownInternalM / 1000.0,
    )

    myRecords = [
        LaParcelRecord(
            mParcelId=pid,
            mHouseholdId=myHouseholdByPid[pid],
            mTenureTier=myTenureByPid[pid],
            mState=myStateByPid[pid],
            mCropName=myCropByPid[pid],
            mCropGroup=myGroupByPid[pid],
            mAreaHa=myAreas[pid],
            mCentroidX=myCentroidsXY[pid][0],
            mCentroidY=myCentroidsXY[pid][1],
            mDistanceM=myMeanDists[pid],
            mMeanElevM=myMeanElevs[pid],
            mMeanSlopeDeg=myMeanSlopes[pid],
            mExposedEdgeM=float(myExposedByPid[pid]),
        )
        for pid in myParcelIds
    ]

    # 7. Polygonize connected parcels using existing GDAL helper
    myPolygons = polygoniseLabels(myLabelGrid, theGeoTransform, theNoData=0)

    return LaPatchworkResult(
        mRegime=myRegime,
        mTargetParcelHa=myTargetHa,
        mHouseholdCount=myHouseholdCount,
        mTotalCropHa=myTotalCropHa,
        mSownHa=sum(myAreas[pid] for pid in mySownIds),
        mFallowHa=sum(myAreas[pid] for pid in myFallowIds),
        mPerennialHa=sum(myAreas[pid] for pid in myPerennialIds),
        mParcels=myRecords,
        mBoundaryStats=myBoundaryStats,
        mLabelGrid=myLabelGrid,
        mStateGrid=myStateGrid,
        mPolygonsByParcelId=myPolygons,
        mGeoTransform=tuple(theGeoTransform),
    )
