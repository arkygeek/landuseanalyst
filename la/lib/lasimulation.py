"""
lasimulation.py — Stage 4 Dynamic Multi-Year / Multi-Generation Agentic
Landscape Simulator (no Qt; uses ``numpy``, ``scipy``, ``laagronomy``,
``laparcels``, ``lainfrastructure``).

Couples:
1. Household demographic growth, generational turnover/inheritance, and
   daughter-household fissioning onto outer clearances (thesis Ch. 5, pp. 317–318).
2. Legume nitrogen fixation vs. cereal N export soil dynamics (``laagronomy.py``)
   feeding back into parcel yields and aggregate arable land demand.
3. Gravity-fed canal irrigation yield & prestige advantage (thesis fn. 5.8).
4. Autonomous satellite pastoral hamlet budding beyond the arable ring and
   abandonment/relocation when expanding cropland engulfs earlier camps
   (thesis Ch. 5, pp. 354–355).
"""

from dataclasses import dataclass, field
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from la.lib.laagentic import normalizeFieldLayoutRegime
from la.lib.laagronomy import (
    DEFAULT_CEREAL_N_EXPORT_KG_PER_HA,
    DEFAULT_FALLOW_N_CREDIT_KG_PER_HA,
    DEFAULT_LEGUME_N_FIXATION_KG_PER_HA,
)
from la.lib.lamanuring import normalizeConfinementStrategy
from la.lib.lainfrastructure import _extractWadisAndCanals
from la.lib.laparcels import (
    STATE_FALLOW,
    STATE_OUTSIDE,
    STATE_PERENNIAL,
    STATE_SOWN,
    _sortAnnualByBearingGap,
    tessellatePatchworkParcels,
)


@dataclass
class LaHouseholdAgent:
    """Agent representing one lineage/daughter farming household."""

    mHouseholdId: int
    mLineageId: int
    mGeneration: int
    mAgeYears: int
    mMembers: float
    mParcelIds: List[int] = field(default_factory=list)
    mHerdUnits: float = 0.0
    mIsSatellitePastoral: bool = False
    mHamletId: Optional[int] = None
    mMeanParcelDistM: float = 0.0
    mIrrigatedParcels: int = 0
    mPrestigeScore: float = 0.0

    def toDict(self) -> Dict:
        return {
            "householdId": int(self.mHouseholdId),
            "lineageId": int(self.mLineageId),
            "generation": int(self.mGeneration),
            "ageYears": int(self.mAgeYears),
            "members": round(self.mMembers, 2),
            "parcelCount": len(self.mParcelIds),
            "herdUnits": round(self.mHerdUnits, 2),
            "isSatellitePastoral": self.mIsSatellitePastoral,
            "hamletId": self.mHamletId,
            "meanParcelDistM": round(self.mMeanParcelDistM, 1),
            "irrigatedParcels": int(self.mIrrigatedParcels),
            "prestigeScore": round(self.mPrestigeScore, 3),
        }


@dataclass
class LaSatelliteHamlet:
    """Pastoral satellite outpost established beyond the expanding arable fringe."""

    mHamletId: int
    mHouseholdId: int
    mX: float
    mY: float
    mDistanceFromMainM: float
    mFoundedYear: int
    mAbandonedYear: Optional[int] = None
    mIsActive: bool = True
    mReason: str = "active_pastoral_camp"

    def toDict(self) -> Dict:
        return {
            "hamletId": int(self.mHamletId),
            "householdId": int(self.mHouseholdId),
            "x": round(self.mX, 2),
            "y": round(self.mY, 2),
            "distanceFromMainM": round(self.mDistanceFromMainM, 1),
            "foundedYear": int(self.mFoundedYear),
            "abandonedYear": self.mAbandonedYear,
            "isActive": self.mIsActive,
            "reason": self.mReason,
        }


@dataclass
class LaSimulationYearStats:
    """Annual settlement-scale demographic, soil, conflict, and hamlet trajectory row."""

    mYear: int
    mPopulation: int
    mHouseholdCount: int
    mClaimedParcels: int
    mCultivatedHa: float
    mSownHa: float
    mFallowHa: float
    mPerennialHa: float
    mArableRingRadiusKm: float
    mMeanSoilNKgHa: float
    mMeanYieldMultiplier: float
    mVulnerableEdgeKm: float
    mTranshumanceMonths: int
    mActiveHamlets: int
    mAbandonedHamlets: int
    mPrestigeGini: float
    mRainfallIndex: float = 1.0
    mIsDroughtYear: bool = False

    def toDict(self) -> Dict:
        return {
            "year": int(self.mYear),
            "population": int(self.mPopulation),
            "householdCount": int(self.mHouseholdCount),
            "claimedParcels": int(self.mClaimedParcels),
            "cultivatedHa": round(self.mCultivatedHa, 2),
            "sownHa": round(self.mSownHa, 2),
            "fallowHa": round(self.mFallowHa, 2),
            "perennialHa": round(self.mPerennialHa, 2),
            "arableRingRadiusKm": round(self.mArableRingRadiusKm, 3),
            "meanSoilNKgHa": round(self.mMeanSoilNKgHa, 2),
            "meanYieldMultiplier": round(self.mMeanYieldMultiplier, 3),
            "vulnerableEdgeKm": round(self.mVulnerableEdgeKm, 2),
            "transhumanceMonths": int(self.mTranshumanceMonths),
            "activeHamlets": int(self.mActiveHamlets),
            "abandonedHamlets": int(self.mAbandonedHamlets),
            "prestigeGini": round(self.mPrestigeGini, 3),
            "rainfallIndex": round(self.mRainfallIndex, 3),
            "isDroughtYear": bool(self.mIsDroughtYear),
        }


@dataclass
class LaFinalParcelSnapshot:
    """End-of-run dynamic tenure, soil nitrogen, and crop state of one parcel."""

    mParcelId: int
    mHouseholdId: int
    mGeneration: int
    mTenureYears: int
    mState: str
    mCropGroup: str
    mIsIrrigated: bool
    mSoilNKgHa: float
    mYieldMultiplier: float
    mAreaHa: float
    mDistanceM: float
    mCentroidX: float
    mCentroidY: float

    def toDict(self) -> Dict:
        return {
            "parcelId": int(self.mParcelId),
            "householdId": int(self.mHouseholdId),
            "generation": int(self.mGeneration),
            "tenureYears": int(self.mTenureYears),
            "state": self.mState,
            "cropGroup": self.mCropGroup,
            "irrigated": self.mIsIrrigated,
            "soilNKgHa": round(self.mSoilNKgHa, 2),
            "yieldMultiplier": round(self.mYieldMultiplier, 3),
            "areaHa": round(self.mAreaHa, 3),
            "distanceM": round(self.mDistanceM, 1),
            "centroidX": round(self.mCentroidX, 2),
            "centroidY": round(self.mCentroidY, 2),
        }


@dataclass
class LaSimulationResult:
    """Complete multi-year Stage 4 dynamic agentic landscape output."""

    mRegime: str
    mSeed: int
    mYearsSimulated: int
    mTrajectory: List[LaSimulationYearStats] = field(default_factory=list)
    mHouseholds: List[LaHouseholdAgent] = field(default_factory=list)
    mSatelliteHamlets: List[LaSatelliteHamlet] = field(default_factory=list)
    mFinalParcels: List[LaFinalParcelSnapshot] = field(default_factory=list)
    mPolygonsByParcelId: Dict[int, List[dict]] = field(default_factory=dict)
    mFinalStateGrid: Optional[np.ndarray] = None
    mGeoTransform: tuple = ()
    mSummaryNote: str = ""
    mYearlyFrames: List[Dict] = field(default_factory=list)
    mClimateRegime: str = "stable"
    mDroughtYearCount: int = 0
    mMinYieldMultiplier: float = 1.0

    def toDict(self) -> Dict:
        return {
            "regime": self.mRegime,
            "seed": int(self.mSeed),
            "yearsSimulated": int(self.mYearsSimulated),
            "climateRegime": self.mClimateRegime,
            "droughtYearCount": int(self.mDroughtYearCount),
            "minYieldMultiplier": round(self.mMinYieldMultiplier, 3),
            "trajectory": [y.toDict() for y in self.mTrajectory],
            "households": [h.toDict() for h in self.mHouseholds],
            "satelliteHamlets": [s.toDict() for s in self.mSatelliteHamlets],
            "finalParcelCount": len(self.mFinalParcels),
            "summaryNote": self.mSummaryNote,
            "yearlyFrames": self.mYearlyFrames,
        }


CLIMATE_PROFILES: Dict[str, str] = {
    "stable": "Stable Holocene Baseline",
    "levantine_variability": "Levantine Inter-Annual Variability",
    "decadal_droughts": "Recurrent Decadal Drought Cycles",
    "drought_4_2ka": "4.2 ka BP Multi-Decadal Aridification Pulse",
}


def normalizeClimateRegime(theRegime: str) -> str:
    """Return canonical climate regime key, falling back to ``'stable'``."""
    myKey = (theRegime or "").strip().lower()
    if myKey in CLIMATE_PROFILES:
        return myKey
    return "stable"


def _generateRainfallSeries(theYears: int, theClimateRegime: str, theSeed: int) -> List[float]:
    """Generate annual precipitation multiplier series around 1.0 (drought < 0.75)."""
    myKey = normalizeClimateRegime(theClimateRegime)
    if myKey == "stable":
        return [1.0] * theYears
    myClimateRng = np.random.default_rng(int(theSeed) + 9973)
    if myKey == "levantine_variability":
        myRho, mySigma, myLo, myHi = 0.35, 0.22, 0.42, 1.38
    elif myKey == "decadal_droughts":
        myRho, mySigma, myLo, myHi = 0.30, 0.16, 0.38, 1.35
    else:
        myRho, mySigma, myLo, myHi = 0.35, 0.16, 0.35, 1.30

    myStartPulse = max(2, int(round(0.35 * theYears)))
    myEndPulse = max(myStartPulse + 3, int(round(0.58 * theYears)))
    myCenter = 0.5 * (myStartPulse + myEndPulse)
    myHalfSpan = max(1.0, 0.5 * (myEndPulse - myStartPulse))

    myOut: List[float] = []
    myPrev = 1.0
    for yr in range(1, theYears + 1):
        myEps = float(myClimateRng.normal(0.0, mySigma))
        myAr = 1.0 + myRho * (myPrev - 1.0) + myEps
        myVal = myAr
        if myKey == "decadal_droughts":
            myPhase = (yr - 1) % 18
            if myPhase in (15, 16, 17) or (theYears <= 20 and yr in (6, 7, 8)):
                myVal -= 0.35
        elif myKey == "drought_4_2ka":
            if myStartPulse <= yr <= myEndPulse:
                myShape = math.cos(0.5 * math.pi * min(1.0, abs(yr - myCenter) / myHalfSpan))
                myVal -= 0.36 * max(0.35, myShape)
        myClamped = max(myLo, min(myHi, myVal))
        myOut.append(round(myClamped, 4))
        myPrev = myAr
    return myOut


def _computeGini(theValues: List[float]) -> float:
    """Exact non-negative Gini coefficient in ``[0.0, 1.0]``."""
    myArr = np.sort(np.maximum(0.0, np.asarray(theValues, dtype=np.float64)))
    myN = len(myArr)
    if myN == 0:
        return 0.0
    myTotal = float(np.sum(myArr))
    if myTotal <= 0.0:
        return 0.0
    myIndex = np.arange(1, myN + 1, dtype=np.float64)
    return float(np.sum((2.0 * myIndex - myN - 1.0) * myArr) / (myN * myTotal))


def _parcelYieldMultiplier(
    theSoilNKgHa: float,
    theIsIrrigated: bool,
    thePhysicalMult: float = 1.0,
    theRainfallIndex: float = 1.0,
) -> float:
    """Map soil mineral/residual N, canal command status, physical health, and rainfall to relative yield."""
    myNitrogenFactor = 0.65 + 0.35 * min(1.0, max(0.0, float(theSoilNKgHa) / 80.0))
    myRain = float(theRainfallIndex)
    if theIsIrrigated:
        myRainFactor = max(0.55, min(1.15, 0.70 + 0.30 * myRain))
    else:
        myRainFactor = max(0.35, min(1.25, 0.25 + 0.75 * myRain))
    return myNitrogenFactor * (1.15 if theIsIrrigated else 1.0) * float(thePhysicalMult) * myRainFactor


def _precomputeParcelEdges(
    theLabelGrid: np.ndarray,
    theGrazingMask: Optional[np.ndarray],
    theCellX: float,
    theCellY: float,
) -> Tuple[Dict[Tuple[int, int], float], Dict[int, float]]:
    """
    Precompute shared parcel-to-parcel border lengths and exterior grazing edge
    lengths from ``theLabelGrid`` so annual conflict measurement runs in <1 ms.
    """
    myRows, myCols = theLabelGrid.shape
    myCropBool = theLabelGrid > 0
    if theGrazingMask is not None:
        myGrazingBool = np.asarray(theGrazingMask, dtype=bool) & (~myCropBool)
    else:
        myGrazingBool = ~myCropBool

    myPairEdges: Dict[Tuple[int, int], float] = {}
    myExtEdges: Dict[int, float] = {}

    def _scanPairs(theLA, theLB, theGA, theGB, theLenM: float) -> None:
        myDiff = (theLA != theLB) & ((theLA > 0) | (theLB > 0))
        if not np.any(myDiff):
            return
        myA = theLA[myDiff]
        myB = theLB[myDiff]
        myGA = theGA[myDiff]
        myGB = theGB[myDiff]

        # Both inside crop mask -> parcel-to-parcel edge
        myBoth = (myA > 0) & (myB > 0)
        if np.any(myBoth):
            myP0 = np.minimum(myA[myBoth], myB[myBoth])
            myP1 = np.maximum(myA[myBoth], myB[myBoth])
            for p0, p1 in zip(myP0.tolist(), myP1.tolist()):
                myKey = (p0, p1)
                myPairEdges[myKey] = myPairEdges.get(myKey, 0.0) + theLenM

        # One inside crop mask, neighbor is grazing/outside
        myExtA = (myA > 0) & (myB == 0) & myGB
        if np.any(myExtA):
            for pid in myA[myExtA].tolist():
                myExtEdges[pid] = myExtEdges.get(pid, 0.0) + theLenM
        myExtB = (myB > 0) & (myA == 0) & myGA
        if np.any(myExtB):
            for pid in myB[myExtB].tolist():
                myExtEdges[pid] = myExtEdges.get(pid, 0.0) + theLenM

    if myCols > 1:
        _scanPairs(
            theLabelGrid[:, :-1], theLabelGrid[:, 1:],
            myGrazingBool[:, :-1], myGrazingBool[:, 1:],
            theCellY,
        )
    if myRows > 1:
        _scanPairs(
            theLabelGrid[:-1, :], theLabelGrid[1:, :],
            myGrazingBool[:-1, :], myGrazingBool[1:, :],
            theCellX,
        )

    if theGrazingMask is None:
        for myBorderLbl, myLenM in (
            (theLabelGrid[:, 0], theCellY),
            (theLabelGrid[:, -1], theCellY),
            (theLabelGrid[0, :], theCellX),
            (theLabelGrid[-1, :], theCellX),
        ):
            for pid in myBorderLbl[myBorderLbl > 0].tolist():
                myExtEdges[pid] = myExtEdges.get(pid, 0.0) + myLenM

    return myPairEdges, myExtEdges


def runAgenticSimulation(
    theDem: np.ndarray,
    theGeoTransform: tuple,
    theArableMask: np.ndarray,
    theSettlementXY: Tuple[float, float],
    theGrazingMask: Optional[np.ndarray] = None,
    theYears: int = 60,
    theInitialPopulation: int = 120,
    theAnnualGrowthRate: float = 0.025,
    theHouseholdSize: float = 6.0,
    theTargetParcelHa: float = 0.75,
    theRegime: str = "generational",
    theLegumeShare: float = 0.15,
    thePerennialShare: float = 0.10,
    theFallowFraction: float = 0.50,
    theBaseCropHaPerPerson: float = 1.40,
    theSatelliteRadiusThresholdKm: float = 0.90,
    theEnableCanals: bool = True,
    theSeed: int = 42,
    theConfinementStrategy: str = "night_folding",
    theDungDiversionPct: float = 50.0,
    theManureNKgPerFallowHa: Optional[float] = None,
    theInnerHaloNKgPerHa: float = 0.0,
    theSoilPhysicalYieldMult: float = 1.0,
    theDistanceGradedParcels: bool = False,
    theFrameStep: int = 0,
    theClimateRegime: str = "stable",
) -> LaSimulationResult:
    """
    Run a multi-year / multi-generation agentic simulation over a DEM arable domain.

    Couples household population growth, lineage tenure inheritance & fissioning,
    legume/cereal/fallow soil nitrogen dynamics, gravity-canal irrigation prestige,
    unfenced perimeter conflict, and satellite pastoral hamlet budding/engulfment.
    """
    myDem = np.asarray(theDem, dtype=np.float64)
    myArableBool = np.asarray(theArableMask, dtype=bool) & np.isfinite(myDem)
    if myDem.shape != myArableBool.shape:
        raise ValueError(f"DEM shape {myDem.shape} does not match arable mask shape {myArableBool.shape}.")
    if int(np.sum(myArableBool)) == 0:
        raise ValueError("Arable mask contains no valid DEM cells.")

    myRegime = normalizeFieldLayoutRegime(theRegime)
    myYears = max(1, int(theYears))
    myInitPop = max(10, int(theInitialPopulation))
    myHouseholdSize = max(2.0, min(20.0, float(theHouseholdSize)))
    myTargetParcelHa = max(0.05, float(theTargetParcelHa))
    myLegumeShare = max(0.0, min(1.0, float(theLegumeShare)))
    myPerennialShare = max(0.0, min(0.80, float(thePerennialShare)))
    myFallowFrac = max(0.0, min(0.90, float(theFallowFraction)))
    myRng = np.random.default_rng(int(theSeed))

    myCellX = abs(float(theGeoTransform[1]))
    myCellY = abs(float(theGeoTransform[5]))
    myCellDiag = math.hypot(myCellX, myCellY)

    # 1. Tessellate full arable domain once into candidate parcels
    myInitHHCount = max(2, int(round(myInitPop / myHouseholdSize)))
    myPatch = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=theGeoTransform,
        theCropMask=myArableBool,
        theSettlementXY=theSettlementXY,
        theGrazingMask=theGrazingMask,
        theTargetParcelHa=myTargetParcelHa,
        theHouseholdCount=myInitHHCount,
        theRegime=myRegime,
        thePerennialFraction=0.0,
        theFallowFraction=myFallowFrac,
        theSeed=int(theSeed),
        theDistanceGradedSize=bool(theDistanceGradedParcels),
    )

    myPairEdges, myExtEdges = _precomputeParcelEdges(myPatch.mLabelGrid, theGrazingMask, myCellX, myCellY)
    myIrrigatedSet: set[int] = set()
    if theEnableCanals:
        _, _, myIrrIds, _ = _extractWadisAndCanals(
            theDem=myDem,
            theGeoTransform=theGeoTransform,
            thePatchwork=myPatch,
            theCellX=myCellX,
            theCellY=myCellY,
            theCellDiag=myCellDiag,
            theMaxCanals=3,
            theMaxCanalGradient=0.035,
            theCommandDistanceM=120.0,
            theWadiAccumFraction=0.012,
        )
        myIrrigatedSet = set(myIrrIds)

    myParcelById = {p.mParcelId: p for p in myPatch.mParcels}
    myCentroids = {p.mParcelId: (p.mCentroidX, p.mCentroidY) for p in myPatch.mParcels}
    myParcelDistOrder = sorted(myParcelById.keys(), key=lambda pid: (myParcelById[pid].mDistanceM, pid))

    # Candidate outer pastoral camp sites (outer grazing + prospective outer arable fringe)
    myValidDem = np.isfinite(myDem)
    if theGrazingMask is not None:
        myCampMask = (np.asarray(theGrazingMask, dtype=bool) | myArableBool) & myValidDem
    else:
        myCampMask = myValidDem
    myCampR, myCampC = np.nonzero(myCampMask)
    mySX, mySY = float(theSettlementXY[0]), float(theSettlementXY[1])
    myCampX = float(theGeoTransform[0]) + (myCampC + 0.5) * float(theGeoTransform[1])
    myCampY = float(theGeoTransform[3]) + (myCampR + 0.5) * float(theGeoTransform[5])
    myCampDist = np.hypot(myCampX - mySX, myCampY - mySY)
    # Stride sample candidate sites so spatial search stays fast on huge grids
    myStride = max(1, len(myCampX) // 1500)
    myCampPool = list(
        zip(
            myCampX[::myStride].tolist(),
            myCampY[::myStride].tolist(),
            myCampDist[::myStride].tolist(),
        )
    )

    # Dynamic per-parcel state
    myOwnerHH: Dict[int, int] = {pid: 0 for pid in myParcelById}
    myGenerationMap: Dict[int, int] = {pid: 0 for pid in myParcelById}
    myTenureYearsMap: Dict[int, int] = {pid: 0 for pid in myParcelById}
    myStateMap: Dict[int, str] = {pid: "unclaimed" for pid in myParcelById}
    myCropGroupMap: Dict[int, str] = {pid: "unclaimed" for pid in myParcelById}
    mySoilNMap: Dict[int, float] = {pid: 90.0 for pid in myParcelById}
    myLastSownStreak: Dict[int, int] = {pid: 0 for pid in myParcelById}

    # Initialize founding households & initial arable footprint
    myHouseholds: List[LaHouseholdAgent] = []
    for myHhIdx in range(1, myInitHHCount + 1):
        myHouseholds.append(
            LaHouseholdAgent(
                mHouseholdId=myHhIdx,
                mLineageId=myHhIdx,
                mGeneration=0,
                mAgeYears=int(myRng.integers(5, 22)),
                mMembers=float(myInitPop) / float(myInitHHCount),
                mHerdUnits=0.25,
            )
        )
    myNextHhId = myInitHHCount + 1

    myInitTargetHa = myInitPop * float(theBaseCropHaPerPerson)
    myInitClaimedHa = 0.0
    myInitCursor = 0
    while myInitClaimedHa < myInitTargetHa and myInitCursor < len(myParcelDistOrder):
        pid = myParcelDistOrder[myInitCursor]
        myInitCursor += 1
        myHh = myHouseholds[(myInitCursor - 1) % len(myHouseholds)]
        myOwnerHH[pid] = myHh.mHouseholdId
        myGenerationMap[pid] = 0
        myStateMap[pid] = "sown"
        myCropGroupMap[pid] = "cereal"
        myHh.mParcelIds.append(pid)
        myInitClaimedHa += myParcelById[pid].mAreaHa

    myUnclaimedSet = set(pid for pid in myParcelDistOrder if myOwnerHH[pid] == 0)
    myHamlets: List[LaSatelliteHamlet] = []
    myNextHamletId = 1
    myTrajectory: List[LaSimulationYearStats] = []
    myFrameStep = (
        max(1, int(theFrameStep))
        if int(theFrameStep or 0) > 0
        else (1 if myYears <= 40 else max(1, int(round(myYears / 40.0))))
    )
    myYearlyFrames: List[Dict] = []
    myClimateRegime = normalizeClimateRegime(theClimateRegime)
    myRainfallSeries = _generateRainfallSeries(myYears, myClimateRegime, int(theSeed))
    myDroughtYears = 0
    myMinMeanYield = 99.0
    myEngulfDistM = max(150.0, 2.5 * max(myCellX, myCellY))

    # 2. Annual discrete simulation loop
    for myYear in range(1, myYears + 1):
        myRainIdx = myRainfallSeries[myYear - 1]
        myIsDrought = myRainIdx < 0.75
        if myIsDrought:
            myDroughtYears += 1
        # A. Demographic growth, generational inheritance & fissioning
        myGrowthStep = float(theAnnualGrowthRate)
        if myRainIdx < 0.68:
            myGrowthStep -= min(0.035, (0.68 - myRainIdx) * 0.08)
        myNewDaughters: List[LaHouseholdAgent] = []
        for myHh in myHouseholds:
            myHh.mMembers = max(1.2, myHh.mMembers * (1.0 + myGrowthStep))
            myHh.mAgeYears += 1
            if myHh.mAgeYears >= 28:
                # Next generation inherits the established lineage core in place
                myHh.mAgeYears = 12
            if myHh.mMembers >= 1.65 * myHouseholdSize:
                mySplitMembers = myHh.mMembers * 0.42
                myHh.mMembers -= mySplitMembers
                myNewDaughters.append(
                    LaHouseholdAgent(
                        mHouseholdId=myNextHhId,
                        mLineageId=myHh.mLineageId,
                        mGeneration=myHh.mGeneration + 1,
                        mAgeYears=1,
                        mMembers=mySplitMembers,
                        mHerdUnits=max(0.15, myHh.mHerdUnits * 0.40),
                    )
                )
                myNextHhId += 1
        myHouseholds.extend(myNewDaughters)

        myTotalPop = int(round(sum(h.mMembers for h in myHouseholds)))
        myClaimedIds = [pid for pid, owner in myOwnerHH.items() if owner > 0]

        # B. Soil-yield coupled arable expansion
        myPhysicalMult = max(0.80, min(1.20, float(theSoilPhysicalYieldMult)))
        if myClaimedIds:
            myMeanYield = sum(
                _parcelYieldMultiplier(mySoilNMap[pid], pid in myIrrigatedSet, myPhysicalMult, myRainIdx)
                for pid in myClaimedIds
            ) / len(myClaimedIds)
        else:
            myMeanYield = myPhysicalMult

        myRequiredHa = (myTotalPop * float(theBaseCropHaPerPerson)) / max(myMeanYield, 0.50)
        myClaimedHa = sum(myParcelById[pid].mAreaHa for pid in myClaimedIds)

        if myClaimedHa < myRequiredHa and myUnclaimedSet:
            myCurrentPerennialHa = sum(
                myParcelById[pid].mAreaHa for pid in myClaimedIds if myStateMap[pid] == "perennial"
            )
            myUnclaimedOrdered = sorted(
                myUnclaimedSet,
                key=lambda pid: (myParcelById[pid].mDistanceM, pid),
            )
            for pid in myUnclaimedOrdered:
                if myClaimedHa >= myRequiredHa:
                    break
                # Prioritize land-poor / younger daughter households for newly cleared fields
                if myRegime == "generational":
                    myNeedy = min(
                        myHouseholds,
                        key=lambda h: (
                            sum(myParcelById[p].mAreaHa for p in h.mParcelIds) / max(h.mMembers, 1.0),
                            -h.mGeneration,
                            h.mHouseholdId,
                        ),
                    )
                else:
                    myNeedy = min(
                        myHouseholds,
                        key=lambda h: (
                            sum(myParcelById[p].mAreaHa for p in h.mParcelIds) / max(h.mMembers, 1.0),
                            h.mHouseholdId,
                        ),
                    )
                myOwnerHH[pid] = myNeedy.mHouseholdId
                myGenerationMap[pid] = myNeedy.mGeneration
                myNeedy.mParcelIds.append(pid)
                myUnclaimedSet.remove(pid)
                myClaimedIds.append(pid)
                myArea = myParcelById[pid].mAreaHa
                myClaimedHa += myArea

                if (myCurrentPerennialHa / max(myClaimedHa, 1e-6)) < myPerennialShare and (
                    myParcelById[pid].mMeanSlopeDeg >= 3.5 or myCurrentPerennialHa == 0.0
                ):
                    myStateMap[pid] = "perennial"
                    myCropGroupMap[pid] = "perennial"
                    myCurrentPerennialHa += myArea
                else:
                    myStateMap[pid] = "sown"
                    myCropGroupMap[pid] = "cereal"

        # Ensure perennial share stays close to target on claimed parcels if slopes permit
        myClaimedPerenHa = sum(myParcelById[pid].mAreaHa for pid in myClaimedIds if myStateMap[pid] == "perennial")
        if myClaimedIds and (myClaimedPerenHa / max(myClaimedHa, 1e-6)) < myPerennialShare * 0.85:
            myNonPeren = sorted(
                (pid for pid in myClaimedIds if myStateMap[pid] != "perennial"),
                key=lambda pid: (-myParcelById[pid].mMeanSlopeDeg, pid),
            )
            for pid in myNonPeren:
                if (myClaimedPerenHa / max(myClaimedHa, 1e-6)) >= myPerennialShare:
                    break
                myStateMap[pid] = "perennial"
                myCropGroupMap[pid] = "perennial"
                myClaimedPerenHa += myParcelById[pid].mAreaHa

        # C. Annual rotation & soil nitrogen update
        myAnnualClaimed = [pid for pid in myClaimedIds if myStateMap[pid] != "perennial"]
        mySownThisYear: List[int] = []
        myFallowThisYear: List[int] = []

        if myAnnualClaimed:
            myAnnualArea = sum(myParcelById[pid].mAreaHa for pid in myAnnualClaimed)
            myTargetSownArea = (1.0 - myFallowFrac) * myAnnualArea

            if myRegime == "block_fallow":
                myWedgeOrder = _sortAnnualByBearingGap(myAnnualClaimed, myCentroids, (mySX, mySY))
                mySplitIdx = len(myWedgeOrder) // 2
                myHalfA = myWedgeOrder[:mySplitIdx]
                myHalfB = myWedgeOrder[mySplitIdx:]
                mySownFirst = myHalfA if (myYear % 2 == 1) else myHalfB
                myFallowSecond = myHalfB if (myYear % 2 == 1) else myHalfA
                mySownThisYear = list(mySownFirst)
                myFallowThisYear = list(myFallowSecond)
            else:
                # Rotate rested fallow parcels back into sown; rest heavily cropped ones
                myRotOrder = sorted(
                    myAnnualClaimed,
                    key=lambda pid: (myLastSownStreak[pid], -mySoilNMap[pid], pid),
                )
                myCumSown = 0.0
                for pid in myRotOrder:
                    if myCumSown < myTargetSownArea:
                        mySownThisYear.append(pid)
                        myCumSown += myParcelById[pid].mAreaHa
                    else:
                        myFallowThisYear.append(pid)

            for pid in myFallowThisYear:
                myStateMap[pid] = "fallow"
                myCropGroupMap[pid] = "fallow"
                myLastSownStreak[pid] = 0

            # Assign N-fixing legumes to lowest-N sown parcels up to myLegumeShare
            myTotalSownArea = sum(myParcelById[pid].mAreaHa for pid in mySownThisYear)
            myTargetLegumeArea = myLegumeShare * myTotalSownArea
            myLegumeOrder = sorted(mySownThisYear, key=lambda pid: (mySoilNMap[pid], pid))
            myCumLegume = 0.0
            for pid in myLegumeOrder:
                myStateMap[pid] = "sown"
                myLastSownStreak[pid] += 1
                if myTargetLegumeArea > 0.0 and (myCumLegume + 0.5 * myParcelById[pid].mAreaHa) <= myTargetLegumeArea:
                    myCropGroupMap[pid] = "legume"
                    myCumLegume += myParcelById[pid].mAreaHa
                else:
                    myCropGroupMap[pid] = "cereal"

        # D. Exact live unfenced edge conflict & transhumance pressure
        myEdgeKm = 0.0
        for pidA, pidB in myPairEdges:
            myLenM = myPairEdges[(pidA, pidB)]
            mySA = myStateMap[pidA]
            mySB = myStateMap[pidB]
            myVulnA = mySA in ("sown", "perennial")
            myVulnB = mySB in ("sown", "perennial")
            myOpenA = mySA in ("fallow", "unclaimed")
            myOpenB = mySB in ("fallow", "unclaimed")
            if (myVulnA and myOpenB) or (myVulnB and myOpenA):
                myEdgeKm += myLenM / 1000.0
        for pid, myLenM in myExtEdges.items():
            if myStateMap[pid] in ("sown", "perennial"):
                myEdgeKm += myLenM / 1000.0

        myArableRadiusKm = math.sqrt(myClaimedHa * 10000.0 / math.pi) / 1000.0 if myClaimedHa > 0.0 else 0.0
        myTransMonths = min(
            8,
            max(0, int(round((myArableRadiusKm / max(theSatelliteRadiusThresholdKm, 0.3)) * 2.5 + myEdgeKm / 40.0))),
        )
        if myIsDrought:
            myTransMonths = min(12, myTransMonths + int(round((0.80 - myRainIdx) * 8.0)))
        myResidenceScale = max(0.25, 1.0 - (myTransMonths / 12.0) * 0.70)
        myDivFrac = max(0.0, min(1.0, float(theDungDiversionPct) / 100.0))
        myConfKey = normalizeConfinementStrategy(theConfinementStrategy)
        if theManureNKgPerFallowHa is not None:
            myFallowManureBonus = min(28.0, max(0.0, float(theManureNKgPerFallowHa)) * (myResidenceScale / 0.75))
            myInnerHaloRate = max(0.0, float(theInnerHaloNKgPerHa))
        else:
            myStrategyFallowBase = {
                "extensive_grazing": 6.0,
                "night_folding": 10.5,
                "stall_corral": 4.0,
                "integrated_rooting_folding": 12.0,
            }[myConfKey]
            myFallowManureBonus = myStrategyFallowBase * (1.0 - 0.55 * myDivFrac) * myResidenceScale
            myHaloBase = 11.0 if myConfKey == "stall_corral" else 3.0
            myInnerHaloRate = (
                float(theInnerHaloNKgPerHa)
                if theInnerHaloNKgPerHa > 0.0
                else myHaloBase * (1.0 - 0.80 * myDivFrac)
            )

        # Apply annual soil N balance + inner-halo manuring + tenure aging
        myMinScale = (0.60 + 0.40 * min(1.10, myRainIdx)) if myRainIdx < 1.0 else 1.0
        for pid in myClaimedIds:
            myTenureYearsMap[pid] += 1
            myGrp = myCropGroupMap[pid]
            myDistM = myParcelById[pid].mDistanceM
            myHaloWeight = 1.0 if myDistM <= 450.0 else max(0.0, 1.0 - (myDistM - 450.0) / 450.0)
            myHaloAdd = myInnerHaloRate * myHaloWeight
            if myGrp == "cereal":
                myDeltaN = -DEFAULT_CEREAL_N_EXPORT_KG_PER_HA + myHaloAdd
            elif myGrp == "legume":
                myDeltaN = DEFAULT_LEGUME_N_FIXATION_KG_PER_HA + myHaloAdd * 0.35
            elif myGrp == "fallow":
                myDeltaN = (DEFAULT_FALLOW_N_CREDIT_KG_PER_HA + myFallowManureBonus + myHaloAdd * 0.50) * myMinScale
            else:
                myDeltaN = 0.1 * (90.0 - mySoilNMap[pid])
            mySoilNMap[pid] = max(15.0, min(160.0, mySoilNMap[pid] + myDeltaN))

        # E. Satellite pastoral hamlet budding & cropland engulfment (thesis pp. 354–355)
        myClaimedCoords = np.asarray(
            [myCentroids[pid] for pid in myClaimedIds], dtype=np.float64
        ) if myClaimedIds else np.zeros((0, 2), dtype=np.float64)

        if len(myClaimedCoords) > 0:
            for myHam in myHamlets:
                if not myHam.mIsActive:
                    continue
                myDists = np.hypot(myClaimedCoords[:, 0] - myHam.mX, myClaimedCoords[:, 1] - myHam.mY)
                if float(np.min(myDists)) <= myEngulfDistM:
                    myHam.mIsActive = False
                    myHam.mAbandonedYear = myYear
                    myHam.mReason = "engulfed_by_cropland"
                    for myHh in myHouseholds:
                        if myHh.mHamletId == myHam.mHamletId:
                            myHh.mIsSatellitePastoral = False
                            myHh.mHamletId = None

        myActiveHamlets = [h for h in myHamlets if h.mIsActive]
        if myArableRadiusKm >= float(theSatelliteRadiusThresholdKm):
            myDesiredHamlets = min(
                8,
                max(1, int((myArableRadiusKm - float(theSatelliteRadiusThresholdKm)) / 0.35) + 1),
            )
        else:
            myDesiredHamlets = 0

        myArableRadiusM = myArableRadiusKm * 1000.0
        while len(myActiveHamlets) < myDesiredHamlets and myCampPool:
            myMinCampDistM = max(myArableRadiusM * 1.12, 300.0)
            myValidSites = [
                (cx, cy, cd)
                for cx, cy, cd in myCampPool
                if cd >= myMinCampDistM
                and all(math.hypot(cx - h.mX, cy - h.mY) >= 250.0 for h in myActiveHamlets)
                and (
                    len(myClaimedCoords) == 0
                    or float(np.min(np.hypot(myClaimedCoords[:, 0] - cx, myClaimedCoords[:, 1] - cy))) > myEngulfDistM * 1.15
                )
            ]
            if not myValidSites:
                break
            # Choose closest outer grazing camp beyond current arable fringe (subject to future engulfment)
            myValidSites.sort(key=lambda item: item[2])
            myPickX, myPickY, myPickDist = myValidSites[0]

            myCandidateHHs = [
                h for h in myHouseholds
                if not h.mIsSatellitePastoral
            ]
            if not myCandidateHHs:
                break
            myPickHH = max(
                myCandidateHHs,
                key=lambda h: (h.mGeneration, -len(h.mParcelIds), h.mHouseholdId),
            )
            myNewHamlet = LaSatelliteHamlet(
                mHamletId=myNextHamletId,
                mHouseholdId=myPickHH.mHouseholdId,
                mX=myPickX,
                mY=myPickY,
                mDistanceFromMainM=myPickDist,
                mFoundedYear=myYear,
                mIsActive=True,
                mReason="active_pastoral_camp",
            )
            myHamlets.append(myNewHamlet)
            myActiveHamlets.append(myNewHamlet)
            myPickHH.mIsSatellitePastoral = True
            myPickHH.mHamletId = myNewHamlet.mHamletId
            myNextHamletId += 1

        # F. Household prestige & Gini inequality
        myPrestigeScores: List[float] = []
        for myHh in myHouseholds:
            myScore = 0.0
            myIrrCnt = 0
            myDistSum = 0.0
            for pid in myHh.mParcelIds:
                myP = myParcelById[pid]
                myDistKm = myP.mDistanceM / 1000.0
                myIsIrr = pid in myIrrigatedSet
                if myIsIrr:
                    myIrrCnt += 1
                myDistSum += myP.mDistanceM
                myScore += (
                    myP.mAreaHa
                    * (1.0 / (0.40 + myDistKm))
                    * (1.35 if myIsIrr else 1.0)
                    * (1.25 if myStateMap[pid] == "perennial" else 1.0)
                    * (1.0 + 0.015 * min(myTenureYearsMap[pid], 40))
                )
            myHh.mIrrigatedParcels = myIrrCnt
            myHh.mMeanParcelDistM = (myDistSum / len(myHh.mParcelIds)) if myHh.mParcelIds else 0.0
            myHh.mPrestigeScore = myScore
            myPrestigeScores.append(myScore)

        myGini = _computeGini(myPrestigeScores)
        mySownHa = sum(myParcelById[pid].mAreaHa for pid in mySownThisYear)
        myFallowHa = sum(myParcelById[pid].mAreaHa for pid in myFallowThisYear)
        myPerennialHa = sum(myParcelById[pid].mAreaHa for pid in myClaimedIds if myStateMap[pid] == "perennial")
        myMeanSoilN = (sum(mySoilNMap[pid] for pid in myClaimedIds) / len(myClaimedIds)) if myClaimedIds else 90.0
        myMeanYieldEnd = (
            sum(
                _parcelYieldMultiplier(mySoilNMap[pid], pid in myIrrigatedSet, myPhysicalMult, myRainIdx)
                for pid in myClaimedIds
            )
            / len(myClaimedIds)
            if myClaimedIds
            else myPhysicalMult
        )
        if myMeanYieldEnd < myMinMeanYield:
            myMinMeanYield = myMeanYieldEnd
        myAbandonedCount = sum(1 for h in myHamlets if not h.mIsActive)

        myTrajectory.append(
            LaSimulationYearStats(
                mYear=myYear,
                mPopulation=myTotalPop,
                mHouseholdCount=len(myHouseholds),
                mClaimedParcels=len(myClaimedIds),
                mCultivatedHa=myClaimedHa,
                mSownHa=mySownHa,
                mFallowHa=myFallowHa,
                mPerennialHa=myPerennialHa,
                mArableRingRadiusKm=myArableRadiusKm,
                mMeanSoilNKgHa=myMeanSoilN,
                mMeanYieldMultiplier=myMeanYieldEnd,
                mVulnerableEdgeKm=myEdgeKm,
                mTranshumanceMonths=myTransMonths,
                mActiveHamlets=len(myActiveHamlets),
                mAbandonedHamlets=myAbandonedCount,
                mPrestigeGini=myGini,
                mRainfallIndex=myRainIdx,
                mIsDroughtYear=myIsDrought,
            )
        )

        if myYear == 1 or myYear == myYears or (myYear % myFrameStep == 0):
            myYearlyFrames.append(
                {
                    "year": int(myYear),
                    "parcels": {
                        str(pid): [
                            myStateMap.get(pid, "unclaimed"),
                            round(mySoilNMap.get(pid, 90.0), 1),
                            round(
                                _parcelYieldMultiplier(
                                    mySoilNMap.get(pid, 90.0),
                                    pid in myIrrigatedSet,
                                    myPhysicalMult,
                                    myRainIdx,
                                ),
                                2,
                            ),
                            int(myOwnerHH.get(pid, 0)),
                        ]
                        for pid in myParcelById
                    },
                }
            )

    # 3. Finalize snapshots and raster state grid
    myStateCodeLut = np.zeros(max(myParcelById.keys()) + 1, dtype=np.uint8)
    mySnapshots: List[LaFinalParcelSnapshot] = []
    myLastRain = myRainfallSeries[-1] if myRainfallSeries else 1.0
    myPhysicalMultFinal = max(0.80, min(1.20, float(theSoilPhysicalYieldMult)))
    for pid in myParcelDistOrder:
        myP = myParcelById[pid]
        mySt = myStateMap[pid]
        myCode = (
            STATE_SOWN if mySt == "sown"
            else (STATE_FALLOW if mySt == "fallow" else (STATE_PERENNIAL if mySt == "perennial" else STATE_OUTSIDE))
        )
        myStateCodeLut[pid] = myCode
        myIsIrr = pid in myIrrigatedSet
        mySoilN = mySoilNMap[pid]
        mySnapshots.append(
            LaFinalParcelSnapshot(
                mParcelId=pid,
                mHouseholdId=myOwnerHH[pid],
                mGeneration=myGenerationMap[pid],
                mTenureYears=myTenureYearsMap[pid],
                mState=mySt,
                mCropGroup=myCropGroupMap[pid],
                mIsIrrigated=myIsIrr,
                mSoilNKgHa=mySoilN,
                mYieldMultiplier=_parcelYieldMultiplier(mySoilN, myIsIrr, myPhysicalMultFinal, myLastRain),
                mAreaHa=myP.mAreaHa,
                mDistanceM=myP.mDistanceM,
                mCentroidX=myP.mCentroidX,
                mCentroidY=myP.mCentroidY,
            )
        )

    myFinalStateGrid = myStateCodeLut[myPatch.mLabelGrid]
    myLast = myTrajectory[-1]
    myClimateNote = (
        f", climate '{myClimateRegime}' ({myDroughtYears} drought yrs, min yield {myMinMeanYield:.2f}x)"
        if myClimateRegime != "stable"
        else ""
    )
    myNote = (
        f"Simulated {myYears} years under '{myRegime}' tenure: population {myInitPop} -> {myLast.mPopulation} "
        f"({myLast.mHouseholdCount} households), cultivated {myLast.mCultivatedHa:.1f} ha, "
        f"mean soil N {myLast.mMeanSoilNKgHa:.1f} kg/ha (yield {myLast.mMeanYieldMultiplier:.2f}x), "
        f"conflict edge {myLast.mVulnerableEdgeKm:.1f} km, "
        f"{myLast.mActiveHamlets} active / {myLast.mAbandonedHamlets} engulfed satellite hamlets, "
        f"prestige Gini {myLast.mPrestigeGini:.3f}{myClimateNote}."
    )

    return LaSimulationResult(
        mRegime=myRegime,
        mSeed=int(theSeed),
        mYearsSimulated=myYears,
        mTrajectory=myTrajectory,
        mHouseholds=myHouseholds,
        mSatelliteHamlets=myHamlets,
        mFinalParcels=mySnapshots,
        mPolygonsByParcelId=myPatch.mPolygonsByParcelId,
        mFinalStateGrid=myFinalStateGrid,
        mGeoTransform=tuple(theGeoTransform),
        mSummaryNote=myNote,
        mYearlyFrames=myYearlyFrames,
        mClimateRegime=myClimateRegime,
        mDroughtYearCount=myDroughtYears,
        mMinYieldMultiplier=myMinMeanYield if myMinMeanYield < 90.0 else 1.0,
    )
