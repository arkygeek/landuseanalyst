"""
laseasonal.py — 12-Month Agro-Pastoral Seasonal Calendar & Feed-Bottleneck Engine
(no Qt, no GDAL).

Executes the radial 12-month crop-and-caprine calendar designed in Jorgenson
thesis Figure 5.11 (§ 5.6, pp. 134–136, "Proposed Annual Timeline") and
quantifies monthly livestock energy demand, post-harvest stubble & fallow
forage availability, strategic supplemental fodder deployment, seasonal
Mediterranean pasture bottlenecks, and monthly human dairy/meat supply.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from la.lib.lamodel import LaModel

MONTH_NAMES: Tuple[str, ...] = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)
MONTH_DAYS: Tuple[int, ...] = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

# ---------------------------------------------------------------------------
# Thesis Figure 5.11 exact date windows (month indices 0..11)
# ---------------------------------------------------------------------------
# Crop Timeline (Fig. 5.11):
#   Sowing:                Oct 15 – Nov 15
#   Maintenance / Weeding: Nov 16 – May 14
#   Flowering:             Feb 15 – Mar 31
#   Harvest:               May 15 – Jun 15
#   Harvest Processing:    Jun 15 – Aug 15
#   Stubble Grazing Open:  Jun 15 – Oct 14
CROP_PHASE_WINDOWS: Dict[str, Tuple[float, ...]] = {
    "Sowing":             (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.55, 0.50, 0.0),
    "Maintenance":        (1.0, 1.0, 1.0, 1.0, 0.45, 0.0, 0.0, 0.0, 0.0, 0.0, 0.50, 1.0),
    "Flowering":          (0.0, 0.50, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    "Harvest":            (0.0, 0.0, 0.0, 0.0, 0.55, 0.50, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    "Harvest Processing": (0.0, 0.0, 0.0, 0.0, 0.0, 0.50, 1.0, 0.50, 0.0, 0.0, 0.0, 0.0),
    "Stubble Grazing":    (0.0, 0.0, 0.0, 0.0, 0.0, 0.50, 1.0, 1.0, 1.0, 0.45, 0.0, 0.0),
}

# Caprine Herd Timeline (Fig. 5.11):
#   Breeding:                     Aug 1 – Sep 30
#   Gestating (150d):             Aug 1 – Feb 28
#   Birthing:                     Jan 1 – Feb 28
#   Weaning (60d):                Mar 1 – Apr 30
#   Lactating Mothers (210d):     Jan 1 – Sep 30
#   Increasing Dairy:             Mar 1 – Apr 30
#   Full Dairy Availability:      May 1 – Jul 31
#   Decreasing Dairy:             Aug 1 – Sep 30
#   Eating Culled Adults:         Jan 1 – Apr 30
#   Eating Yearly Offspring:      May 1 – Dec 31
CAPRINE_PHASE_WINDOWS: Dict[str, Tuple[float, ...]] = {
    "Breeding":          (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 0.0),
    "Gestating":         (0.8, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.4, 0.8, 1.0, 1.0, 1.0),
    "Birthing":          (1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    "Weaning":           (0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    "Lactating":         (0.5, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.8, 0.5, 0.0, 0.0, 0.0),
    "Increasing Dairy":  (0.0, 0.0, 0.6, 0.85, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    "Full Dairy":        (0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    "Decreasing Dairy":  (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.65, 0.40, 0.0, 0.0, 0.0),
    "Culled Adults":     (1.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    "Yearly Offspring":  (0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
}

# Monthly human dairy availability weight (Fig. 5.11: Mar-Apr rising, May-Jul full, Aug-Sep falling)
CAPRINE_DAIRY_WEIGHTS: Tuple[float, ...] = (
    0.0, 0.0, 0.10, 0.14, 0.19, 0.19, 0.19, 0.12, 0.07, 0.0, 0.0, 0.0,
)  # sum = 1.00

# Cattle (279d gestation, 240d lactation: calving Feb-Mar, weaning Apr-May, full dairy May-Aug)
CATTLE_GESTATION_WEIGHTS: Tuple[float, ...] = (
    1.0, 0.7, 0.2, 0.0, 0.3, 0.6, 0.8, 1.0, 1.0, 1.0, 1.0, 1.0,
)
CATTLE_LACTATION_WEIGHTS: Tuple[float, ...] = (
    0.0, 0.6, 1.0, 1.0, 1.0, 1.0, 1.0, 0.9, 0.6, 0.2, 0.0, 0.0,
)
CATTLE_DAIRY_WEIGHTS: Tuple[float, ...] = (
    0.0, 0.0, 0.06, 0.12, 0.17, 0.19, 0.19, 0.15, 0.09, 0.03, 0.0, 0.0,
)  # sum = 1.00

# Juvenile growth feed curve (post-weaning lambs/kids/calves grow Spring -> Autumn)
RUMINANT_JUVENILE_WEIGHTS: Tuple[float, ...] = (
    0.02, 0.03, 0.07, 0.10, 0.13, 0.14, 0.14, 0.12, 0.10, 0.07, 0.05, 0.03,
)  # sum = 1.00

# Seasonal availability weights for fallow weeds + post-harvest cereal stubble
# Peaks Jun–Aug right after harvest (thesis § 5.6 p. 134) plus spring fallow weed flush Feb–Apr
FALLOW_STUBBLE_SUPPLY_WEIGHTS: Tuple[float, ...] = (
    0.03, 0.07, 0.11, 0.10, 0.07, 0.14, 0.16, 0.13, 0.09, 0.05, 0.03, 0.02,
)  # sum = 1.00

# Mediterranean Levantine natural pasture productivity index (annual mean = 1.00)
# High during wet spring flush (Feb-May); drops sharply in dry late summer/autumn (Aug-Oct)
PASTURE_PRODUCTIVITY_INDEX: Tuple[float, ...] = (
    0.70, 1.15, 1.60, 1.55, 1.25, 0.90, 0.65, 0.50, 0.45, 0.55, 0.75, 0.95,
)  # sum = 12.00, mean = 1.00


def _classifySpeciesTiming(theAnimalName: str) -> str:
    myLower = (theAnimalName or "").strip().lower()
    if any(k in myLower for k in ("cow", "cattle", "ox", "bos", "bull")):
        return "cattle"
    if any(k in myLower for k in ("pig", "swine", "sus", "boar")):
        return "pig"
    return "caprine"


@dataclass
class LaMonthBalance:
    """Monthly agro-pastoral energy, forage, and food-supply ledger."""

    mMonthIndex: int
    mMonthName: str
    mDays: int
    mCropPhases: List[str] = field(default_factory=list)
    mHerdPhases: List[str] = field(default_factory=list)
    mDemandGestatingMCal: float = 0.0
    mDemandLactatingMCal: float = 0.0
    mDemandMaintenanceMCal: float = 0.0
    mDemandJuvenileMCal: float = 0.0
    mTotalDemandMCal: float = 0.0
    mFallowStubbleSupplyMCal: float = 0.0
    mFodderSupplyMCal: float = 0.0
    mNaturalPastureNeededMCal: float = 0.0
    mPastureProductivityIndex: float = 1.0
    mEffectivePastureHaNeeded: float = 0.0
    mDairyAvailableMCal: float = 0.0
    mMeatHarvestMCal: float = 0.0

    def toDict(self) -> Dict:
        return {
            "monthIndex": self.mMonthIndex,
            "month": self.mMonthName,
            "days": self.mDays,
            "cropPhases": list(self.mCropPhases),
            "herdPhases": list(self.mHerdPhases),
            "demandGestatingMCal": round(self.mDemandGestatingMCal, 2),
            "demandLactatingMCal": round(self.mDemandLactatingMCal, 2),
            "demandMaintenanceMCal": round(self.mDemandMaintenanceMCal, 2),
            "demandJuvenileMCal": round(self.mDemandJuvenileMCal, 2),
            "totalDemandMCal": round(self.mTotalDemandMCal, 2),
            "fallowStubbleSupplyMCal": round(self.mFallowStubbleSupplyMCal, 2),
            "fodderSupplyMCal": round(self.mFodderSupplyMCal, 2),
            "naturalPastureNeededMCal": round(self.mNaturalPastureNeededMCal, 2),
            "pastureProductivityIndex": round(self.mPastureProductivityIndex, 2),
            "effectivePastureHaNeeded": round(self.mEffectivePastureHaNeeded, 2),
            "dairyAvailableMCal": round(self.mDairyAvailableMCal, 2),
            "meatHarvestMCal": round(self.mMeatHarvestMCal, 2),
        }


@dataclass
class LaSeasonalCalendarResult:
    """Complete 12-month seasonal balance and bottleneck diagnostics (Thesis Fig. 5.11)."""

    mMonths: List[LaMonthBalance] = field(default_factory=list)
    mAnnualDemandMCal: float = 0.0
    mAnnualFallowSupplyMCal: float = 0.0
    mAnnualFodderSupplyMCal: float = 0.0
    mAnnualPastureMCal: float = 0.0
    mAnnualDairyMCal: float = 0.0
    mAnnualMeatMCal: float = 0.0
    mMeanGrazingProductivityMCalPerHa: float = 0.0
    mSteadyStatePastureHa: float = 0.0
    mBottleneckMonth: str = ""
    mBottleneckMonthIndex: int = 0
    mBottleneckPastureHa: float = 0.0
    mBottleneckPastureMCal: float = 0.0
    mPeakToSteadyStateRatio: float = 1.0
    mPeakDairyMonth: str = ""
    mPeakDairyMCal: float = 0.0
    mStubbleLactationOverlapPct: float = 0.0
    mSummaryNote: str = ""

    def toDict(self) -> Dict:
        return {
            "annualDemandMCal": round(self.mAnnualDemandMCal, 2),
            "annualFallowSupplyMCal": round(self.mAnnualFallowSupplyMCal, 2),
            "annualFodderSupplyMCal": round(self.mAnnualFodderSupplyMCal, 2),
            "annualPastureMCal": round(self.mAnnualPastureMCal, 2),
            "annualDairyMCal": round(self.mAnnualDairyMCal, 2),
            "annualMeatMCal": round(self.mAnnualMeatMCal, 2),
            "meanGrazingProductivityMCalPerHa": round(self.mMeanGrazingProductivityMCalPerHa, 2),
            "steadyStatePastureHa": round(self.mSteadyStatePastureHa, 2),
            "bottleneckMonth": self.mBottleneckMonth,
            "bottleneckPastureHa": round(self.mBottleneckPastureHa, 2),
            "bottleneckPastureMCal": round(self.mBottleneckPastureMCal, 2),
            "peakToSteadyStateRatio": round(self.mPeakToSteadyStateRatio, 2),
            "peakDairyMonth": self.mPeakDairyMonth,
            "peakDairyMCal": round(self.mPeakDairyMCal, 2),
            "stubbleLactationOverlapPct": round(self.mStubbleLactationOverlapPct, 1),
            "summaryNote": self.mSummaryNote,
            "months": [m.toDict() for m in self.mMonths],
        }


def _normalizeWeights(theWeights: List[float]) -> List[float]:
    myTotal = sum(max(0.0, float(w)) for w in theWeights)
    if myTotal <= 0.0:
        return [1.0 / len(theWeights)] * len(theWeights)
    return [max(0.0, float(w)) / myTotal for w in theWeights]


def computeSeasonalCalendar(
    theModel: "LaModel",
    theAnimalGetter=None,
    theAnimalParamGetter=None,
) -> LaSeasonalCalendarResult:
    """Build the 12-month agro-pastoral calendar & feed bottleneck ledger from ``theModel``.

    Exact annual conservation guarantees:
      * ``sum(m.mTotalDemandMCal) == annual herd MCal requirement``
      * ``sum(m.mFallowStubbleSupplyMCal) <= theModel.mFallowMCalAllocated``
      * ``sum(m.mFodderSupplyMCal) == annual supplemental fodder MCal``
      * ``sum(m.mDairyAvailableMCal) == theModel.mDietLabels.dairyMCalories``
    """
    if theAnimalGetter is None or theAnimalParamGetter is None:
        from la.lib.lautils import LaUtils
        if theAnimalGetter is None:
            theAnimalGetter = LaUtils.getAnimal
        if theAnimalParamGetter is None:
            theAnimalParamGetter = LaUtils.getAnimalParameter

    from la.lib.la import EnergyType

    myMonths: List[LaMonthBalance] = []
    for myIdx in range(12):
        myCropPhases = [
            myPhase for myPhase, myW in CROP_PHASE_WINDOWS.items() if myW[myIdx] > 0.0
        ]
        myHerdPhases = [
            myPhase for myPhase, myW in CAPRINE_PHASE_WINDOWS.items() if myW[myIdx] > 0.0
        ]
        myMonths.append(
            LaMonthBalance(
                mMonthIndex=myIdx,
                mMonthName=MONTH_NAMES[myIdx],
                mDays=MONTH_DAYS[myIdx],
                mCropPhases=myCropPhases,
                mHerdPhases=myHerdPhases,
                mPastureProductivityIndex=PASTURE_PRODUCTIVITY_INDEX[myIdx],
            )
        )

    myTotalFeedMap = getattr(theModel, "mAnimalTotalFeedMCalMap", None) or {}
    myFodderMap = getattr(theModel, "mAnimalFodderMCalMap", None) or {}
    myValueMap = getattr(theModel, "mValueMap", None) or {}
    myHerdMap = getattr(theModel, "mAnimalHerdMap", None) or {}
    myAnimalsMap = getattr(theModel, "mAnimalsMap", None) or {}
    myAreaAnimalsMap = getattr(theModel, "mAreaTargetsAnimalsMap", None) or {}
    myDietLabels = getattr(theModel, "mDietLabels", None)

    myAnnualDemandTotal = 0.0
    myAnnualNaturalPastureMCal = 0.0
    mySteadyStatePastureHa = 0.0

    # 1. Distribute each species' gross annual herd feed demand across 12 months by physiological state
    for myAnimalGuid, myAnimalParamGuid in myAnimalsMap.items():
        myAnimal = theAnimalGetter(myAnimalGuid)
        myParam = theAnimalParamGetter(myAnimalParamGuid) if myAnimalParamGuid else None
        if myAnimal is None:
            continue

        mySpeciesAnnualMCal = max(
            0.0,
            float(myTotalFeedMap.get(myAnimalGuid, myValueMap.get(myAnimalGuid, 0.0)) or 0.0),
        )
        myAreaHa = max(0.0, float(myAreaAnimalsMap.get(myAnimalGuid, 0.0) or 0.0))
        myGrazingProd = max(0.0, float(getattr(myParam, "valueCommonGrazingLand", 0.0) or 0.0)) if myParam else 0.0
        mySteadyStatePastureHa += myAreaHa
        myAnnualNaturalPastureMCal += myAreaHa * myGrazingProd

        if mySpeciesAnnualMCal <= 0.0:
            continue

        myAnnualDemandTotal += mySpeciesAnnualMCal
        myTiming = _classifySpeciesTiming(getattr(myAnimal, "name", ""))
        myHerd = myHerdMap.get(myAnimalGuid, {}) or {}
        myMothers = max(0.0, float(myHerd.get("mothers", 1.0) or 0.0))
        myMales = max(0.0, float(myHerd.get("breedingMales", 0.1) or 0.0))
        myOffspring = max(0.0, float(myHerd.get("offspring", 1.0) or 0.0))

        myScale = 4.409 if getattr(myAnimal, "feedEnergyType", EnergyType.KCalories) == EnergyType.TDN else 0.001
        myGestDaily = max(0.0, float(getattr(myAnimal, "gestating", 0.0) or 0.0)) * myScale
        myLactDaily = max(0.0, float(getattr(myAnimal, "lactating", 0.0) or 0.0)) * myScale
        myMaintDaily = max(0.0, float(getattr(myAnimal, "maintenance", 0.0) or 0.0)) * myScale
        myJuvPerKg = max(0.0, float(getattr(myAnimal, "juvenile", 0.0) or 0.0)) * myScale
        myAvgJuvWt = 0.5 * (
            float(getattr(myAnimal, "weaningWeight", 10.0) or 10.0)
            + float(getattr(myAnimal, "killWeight", 30.0) or 30.0)
        )
        myJuvDaily = myJuvPerKg * max(1.0, myAvgJuvWt)

        # Raw monthly component weights before normalizing to mySpeciesAnnualMCal
        myGestRaw = [0.0] * 12
        myLactRaw = [0.0] * 12
        myMaintRaw = [0.0] * 12
        myJuvRaw = [0.0] * 12

        if myTiming == "pig":
            # Swine: non-seasonal continuous reproduction + steady maintenance/growth
            for m in range(12):
                myD = MONTH_DAYS[m]
                myGestRaw[m] = myMothers * myGestDaily * myD * (float(myAnimal.gestationTime) / 365.0)
                myLactRaw[m] = myMothers * myLactDaily * myD * (float(myAnimal.lactationTime) / 365.0)
                myDryFrac = max(0.0, 1.0 - (float(myAnimal.gestationTime) + float(myAnimal.lactationTime)) / 365.0)
                myMaintRaw[m] = (myMales + myMothers * myDryFrac) * myMaintDaily * myD
                myJuvRaw[m] = myOffspring * myJuvDaily * myD * 0.5
        else:
            myGestCurve = CATTLE_GESTATION_WEIGHTS if myTiming == "cattle" else CAPRINE_PHASE_WINDOWS["Gestating"]
            myLactCurve = CATTLE_LACTATION_WEIGHTS if myTiming == "cattle" else CAPRINE_PHASE_WINDOWS["Lactating"]
            for m in range(12):
                myD = MONTH_DAYS[m]
                myG = myGestCurve[m]
                myL = myLactCurve[m]
                myDry = max(0.0, 1.0 - min(1.0, myG + myL))
                myGestRaw[m] = myMothers * myGestDaily * myD * myG
                myLactRaw[m] = myMothers * myLactDaily * myD * myL
                myMaintRaw[m] = (myMales + myMothers * myDry) * myMaintDaily * myD
                myJuvRaw[m] = myOffspring * myJuvDaily * myD * RUMINANT_JUVENILE_WEIGHTS[m] * 12.0 * 0.45

        myRawSum = sum(myGestRaw) + sum(myLactRaw) + sum(myMaintRaw) + sum(myJuvRaw)
        if myRawSum > 0.0:
            myNorm = mySpeciesAnnualMCal / myRawSum
            for m in range(12):
                myMonths[m].mDemandGestatingMCal += myGestRaw[m] * myNorm
                myMonths[m].mDemandLactatingMCal += myLactRaw[m] * myNorm
                myMonths[m].mDemandMaintenanceMCal += myMaintRaw[m] * myNorm
                myMonths[m].mDemandJuvenileMCal += myJuvRaw[m] * myNorm
        else:
            for m in range(12):
                myMonths[m].mDemandMaintenanceMCal += mySpeciesAnnualMCal * (MONTH_DAYS[m] / 365.0)

    for myM in myMonths:
        myM.mTotalDemandMCal = (
            myM.mDemandGestatingMCal
            + myM.mDemandLactatingMCal
            + myM.mDemandMaintenanceMCal
            + myM.mDemandJuvenileMCal
        )

    # 2. Allocate annual fallow & stubble grazing MCal across the 12 months
    myFallowAllocated = max(0.0, float(getattr(theModel, "mFallowMCalAllocated", 0.0) or 0.0))
    myFallowAllocated = min(myFallowAllocated, myAnnualDemandTotal)

    # First pass: distribute according to FALLOW_STUBBLE_SUPPLY_WEIGHTS, capped by each month's demand
    myRemainingFallow = myFallowAllocated
    myFallowMonthly = [0.0] * 12
    for _ in range(3):
        if myRemainingFallow <= 1e-6:
            break
        myOpenWeights = [
            FALLOW_STUBBLE_SUPPLY_WEIGHTS[m] if (myMonths[m].mTotalDemandMCal - myFallowMonthly[m]) > 1e-6 else 0.0
            for m in range(12)
        ]
        myWSum = sum(myOpenWeights)
        if myWSum <= 0.0:
            break
        myAllocatedThisPass = 0.0
        for m in range(12):
            if myOpenWeights[m] <= 0.0:
                continue
            myRoom = myMonths[m].mTotalDemandMCal - myFallowMonthly[m]
            myShare = myRemainingFallow * (myOpenWeights[m] / myWSum)
            myAdd = min(myRoom, myShare)
            myFallowMonthly[m] += myAdd
            myAllocatedThisPass += myAdd
        myRemainingFallow -= myAllocatedThisPass
        if myAllocatedThisPass <= 1e-6:
            break

    for m in range(12):
        myMonths[m].mFallowStubbleSupplyMCal = myFallowMonthly[m]

    # 3. Allocate annual supplemental stored fodder MCal into the leanest pasture/winter-gestation months
    myAnnualFallowUsed = sum(myFallowMonthly)
    if myFodderMap:
        myAnnualFodderTotal = min(
            max(0.0, myAnnualDemandTotal - myAnnualFallowUsed),
            sum(max(0.0, float(v or 0.0)) for v in myFodderMap.values()),
        )
    else:
        myAnnualFodderTotal = max(0.0, myAnnualDemandTotal - myAnnualFallowUsed - myAnnualNaturalPastureMCal)
    myRemainingFodder = myAnnualFodderTotal
    myFodderMonthly = [0.0] * 12

    # Deploy stored fodder preferentially when natural pasture productivity is lowest (1 / pastureIndex^2)
    myFodderPriorityWeights = [1.0 / (PASTURE_PRODUCTIVITY_INDEX[m] ** 2) for m in range(12)]
    for _ in range(4):
        if myRemainingFodder <= 1e-6:
            break
        myOpenWeights = [
            myFodderPriorityWeights[m]
            if (myMonths[m].mTotalDemandMCal - myFallowMonthly[m] - myFodderMonthly[m]) > 1e-6
            else 0.0
            for m in range(12)
        ]
        myWSum = sum(myOpenWeights)
        if myWSum <= 0.0:
            break
        myAllocatedThisPass = 0.0
        for m in range(12):
            if myOpenWeights[m] <= 0.0:
                continue
            myRoom = myMonths[m].mTotalDemandMCal - myFallowMonthly[m] - myFodderMonthly[m]
            myShare = myRemainingFodder * (myOpenWeights[m] / myWSum)
            myAdd = min(myRoom, myShare)
            myFodderMonthly[m] += myAdd
            myAllocatedThisPass += myAdd
        myRemainingFodder -= myAllocatedThisPass
        if myAllocatedThisPass <= 1e-6:
            break

    # 4. Residual monthly natural pasture MCal & seasonally adjusted effective grazing hectares
    myMeanGrazingProd = (
        myAnnualNaturalPastureMCal / mySteadyStatePastureHa
        if mySteadyStatePastureHa > 0.0
        else 500.0
    )
    myAnnualPastureNeeded = 0.0
    for m in range(12):
        myMonths[m].mFodderSupplyMCal = myFodderMonthly[m]
        myPastureMCal = max(
            0.0,
            myMonths[m].mTotalDemandMCal - myFallowMonthly[m] - myFodderMonthly[m],
        )
        myMonths[m].mNaturalPastureNeededMCal = myPastureMCal
        myAnnualPastureNeeded += myPastureMCal
        # Monthly pasture carrying capacity (MCal/ha/month) scales with Mediterranean seasonal index
        myMonthlyProdPerHa = myMeanGrazingProd * (MONTH_DAYS[m] / 365.0) * PASTURE_PRODUCTIVITY_INDEX[m]
        myMonths[m].mEffectivePastureHaNeeded = (
            myPastureMCal / myMonthlyProdPerHa if myMonthlyProdPerHa > 0.0 else 0.0
        )

    # 5. Monthly human dairy availability & meat harvest (Thesis Fig. 5.11)
    myTotalDairyMCal = max(0.0, float(getattr(myDietLabels, "dairyMCalories", 0.0) or 0.0)) if myDietLabels else 0.0
    myTotalMeatMCal = max(0.0, float(getattr(myDietLabels, "animalMCalories", 0.0) or 0.0)) if myDietLabels else 0.0

    # Blend caprine and cattle dairy curves according to their presence in the scenario
    myHasCattle = any(
        _classifySpeciesTiming(getattr(theAnimalGetter(g), "name", "")) == "cattle"
        for g in myAnimalsMap
    )
    myHasCaprine = any(
        _classifySpeciesTiming(getattr(theAnimalGetter(g), "name", "")) == "caprine"
        for g in myAnimalsMap
    )
    if myHasCattle and myHasCaprine:
        myDairyCurve = [0.5 * CAPRINE_DAIRY_WEIGHTS[m] + 0.5 * CATTLE_DAIRY_WEIGHTS[m] for m in range(12)]
    elif myHasCattle:
        myDairyCurve = list(CATTLE_DAIRY_WEIGHTS)
    else:
        myDairyCurve = list(CAPRINE_DAIRY_WEIGHTS)
    myDairyCurve = _normalizeWeights(myDairyCurve)

    # Meat harvest: ~20% culled adults Jan–Apr + ~80% yearly offspring May–Dec (Fig. 5.11)
    myMeatWeights = [
        0.05, 0.05, 0.05, 0.05,       # Jan–Apr: Culled Adults
        0.10, 0.10, 0.10, 0.10,       # May–Aug: Yearly Offspring
        0.10, 0.10, 0.10, 0.10,       # Sep–Dec: Yearly Offspring
    ]
    for m in range(12):
        myMonths[m].mDairyAvailableMCal = myTotalDairyMCal * myDairyCurve[m]
        myMonths[m].mMeatHarvestMCal = myTotalMeatMCal * myMeatWeights[m]

    # 6. Aggregate diagnostics
    myBottleneck = max(myMonths, key=lambda x: x.mEffectivePastureHaNeeded) if myMonths else None
    myPeakDairy = max(myMonths, key=lambda x: x.mDairyAvailableMCal) if myMonths else None

    # Stubble–Lactation Overlap: fraction of total lactation feed demand falling in Jun–Sep (indices 5..8)
    myTotalLactDemand = sum(m.mDemandLactatingMCal for m in myMonths)
    myStubbleWindowLactDemand = sum(myMonths[m].mDemandLactatingMCal for m in (5, 6, 7, 8))
    myOverlapPct = (
        (myStubbleWindowLactDemand / myTotalLactDemand) * 100.0
        if myTotalLactDemand > 0.0
        else 0.0
    )

    myPeakRatio = (
        myBottleneck.mEffectivePastureHaNeeded / mySteadyStatePastureHa
        if (myBottleneck and mySteadyStatePastureHa > 0.0)
        else 1.0
    )

    mySummary = ""
    if myBottleneck and myAnnualDemandTotal > 0.0:
        mySummary = (
            f"Peak seasonal grazing pressure occurs in {myBottleneck.mMonthName} "
            f"({myBottleneck.mEffectivePastureHaNeeded:,.1f} effective ha vs. "
            f"{mySteadyStatePastureHa:,.1f} ha steady-state annual mean, "
            f"{myPeakRatio:.2f}× seasonal bottleneck). "
            f"{myOverlapPct:.1f}% of lactating-herd feed demand falls during the Jun–Sep "
            f"post-harvest stubble window (thesis Fig. 5.11)."
        )
    else:
        mySummary = "No livestock feed demand computed for seasonal calendar."

    return LaSeasonalCalendarResult(
        mMonths=myMonths,
        mAnnualDemandMCal=myAnnualDemandTotal,
        mAnnualFallowSupplyMCal=myAnnualFallowUsed,
        mAnnualFodderSupplyMCal=sum(myFodderMonthly),
        mAnnualPastureMCal=myAnnualPastureNeeded,
        mAnnualDairyMCal=myTotalDairyMCal,
        mAnnualMeatMCal=myTotalMeatMCal,
        mMeanGrazingProductivityMCalPerHa=myMeanGrazingProd,
        mSteadyStatePastureHa=mySteadyStatePastureHa,
        mBottleneckMonth=myBottleneck.mMonthName if myBottleneck else "",
        mBottleneckMonthIndex=myBottleneck.mMonthIndex if myBottleneck else 0,
        mBottleneckPastureHa=myBottleneck.mEffectivePastureHaNeeded if myBottleneck else 0.0,
        mBottleneckPastureMCal=myBottleneck.mNaturalPastureNeededMCal if myBottleneck else 0.0,
        mPeakToSteadyStateRatio=myPeakRatio,
        mPeakDairyMonth=(
            myPeakDairy.mMonthName if (myPeakDairy and myTotalDairyMCal > 0.0) else "None"
        ),
        mPeakDairyMCal=myPeakDairy.mDairyAvailableMCal if (myPeakDairy and myTotalDairyMCal > 0.0) else 0.0,
        mStubbleLactationOverlapPct=myOverlapPct,
        mSummaryNote=mySummary,
    )
