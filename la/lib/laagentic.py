"""
laagentic.py — Stage 1 Agentic Intra-Catchment Landscape Engine
("Life Without Barbed Wire"; no Qt, no GDAL).

Implements the non-spatial / seasonal foundation of the four-stage Agentic
Landscape Roadmap grounded in Jorgenson's thesis:

1. **Household, Parcel & Shepherd Labor Disaggregation** (thesis Ch. 5,
   pp. 317–318; § 7.2, pp. 364–365):
   Partitions settlement population into household farming units and breaks
   down herd demographics into animals per household and shepherd management
   units (e.g., ~15 cattle per shepherd).
2. **Unfenced Crop-Edge ("No Barbed Wire") Conflict Model**:
   Estimates manageable ard-plough parcel counts and compares exposed
   crop–herd conflict perimeters across three tenure / field-layout regimes:
   ``scattered`` (household patchwork strips), ``generational`` (concentric
   age/lineage rings, thesis pp. 317–318), and ``block_fallow`` (two-sector
   open-field *musha'* rotation), plus perennial enclosure risk (olives/grapes).
3. **12-Month Crop-Stage Vulnerability & Transhumance Pressure** (thesis
   Ch. 5, pp. 318, 326, 354–355; coupled to ``laseasonal.py`` Fig. 5.11):
   Combines crop phenology (Nov–May vulnerable growing season vs. Jul–Sep open
   stubble grazing), perennial browsing vulnerability, arable-ring commuting
   radius, seasonal pasture push, and vigilance labor strain to predict when
   herds stay on valley-floor stubble, graze guarded local fallow, or move off
   into hill/steppe transhumance.
"""

from dataclasses import dataclass, field
import math
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING

from la.lib.laagronomy import classifyCropGroup
from la.lib.laseasonal import MONTH_NAMES

if TYPE_CHECKING:
    from la.lib.lamodel import LaModel

# ---------------------------------------------------------------------------
# Constants & Archaeological Defaults
# ---------------------------------------------------------------------------
DEFAULT_HOUSEHOLD_SIZE = 6.0
DEFAULT_TARGET_PARCEL_HA = 0.75
DEFAULT_FIELD_LAYOUT_REGIME = "scattered"

VALID_FIELD_LAYOUT_REGIMES: Tuple[str, ...] = (
    "scattered",
    "generational",
    "block_fallow",
)

REGIME_LABELS: Dict[str, str] = {
    "scattered": "Scattered patchwork strips",
    "generational": "Generational concentric rings (thesis)",
    "block_fallow": "Block-fallowed two-sector (musha')",
}

WORKING_ADULT_FRACTION = 0.55

# Manageable herd size per full-time shepherd/herder (thesis § 7.2 p. 364: ~15 cattle)
SHEPHERD_CAPACITY_BY_SPECIES: Dict[str, float] = {
    "cattle": 15.0,
    "sheep": 60.0,
    "goat": 50.0,
    "pig": 25.0,
    "other": 30.0,
}

# Relative crop/perennial browsing & trampling risk without barbed-wire fencing
SPECIES_BROWSING_RISK: Dict[str, float] = {
    "goat": 1.35,    # agile browser, severe threat to vines, olives, and standing grain
    "cattle": 1.15,  # heavy trampling and bulk crop damage
    "sheep": 0.90,   # tight flocking grazer, easier boundary control
    "pig": 0.85,     # localized rooting threat near settlement gardens/fields
    "other": 1.00,
}

# Approximate adult equivalents per grazing hectare when mAnimalHerdMap is empty (AF-ID)
_FALLBACK_ADULTS_PER_HA: Dict[str, float] = {
    "cattle": 1.8,
    "sheep": 7.5,
    "goat": 8.0,
    "pig": 6.0,
    "other": 4.0,
}

# Monthly Annual-Crop Vulnerability (Jan..Dec) aligned to Thesis Fig. 5.11:
# Nov–Feb germination/tillering, Feb–Apr flowering/heading peak, May–Jun harvest,
# Jul–Sep post-harvest open stubble (0.00 = grazing beneficial), Oct prep/sowing.
ANNUAL_CROP_VULNERABILITY: Tuple[float, ...] = (
    0.85, 0.95, 1.00, 1.00, 0.85, 0.35, 0.00, 0.00, 0.00, 0.25, 0.60, 0.80,
)

# Monthly Perennial Browsing Vulnerability (vines/olives): high bud-break/fruiting
# (Mar–Sep), moderate bark/shoot browsing during winter dormancy (Oct–Feb).
PERENNIAL_CROP_VULNERABILITY: Tuple[float, ...] = (
    0.45, 0.50, 0.75, 0.85, 0.90, 0.90, 0.85, 0.80, 0.75, 0.55, 0.50, 0.45,
)

# Perimeter geometry & vigilance constants
STRIP_PERIMETER_FACTOR = 1.12       # ~2:1 rectangular ard-plough strip vs. square
SCATTERED_EXPOSED_FRACTION = 0.65   # strip edges exposed to fallow/tracks/grazing
PERENNIAL_EXPOSED_FRACTION = 0.55   # grouped terrace/orchard exterior exposure
VIGILANCE_KM_PER_GUARD = 1.20       # km of unfenced crop–herd interface patrolled per watcher
ARABLE_COMMUTE_THRESHOLD_KM = 3.50  # radius where daily herding transit out/back breaks down
TRANSHUMANCE_PRESSURE_THRESHOLD = 0.55


def normalizeFieldLayoutRegime(theRegime: str) -> str:
    """Return a canonical field-layout regime key, falling back to ``'scattered'``."""
    myKey = (theRegime or "").strip().lower()
    if myKey in VALID_FIELD_LAYOUT_REGIMES:
        return myKey
    return DEFAULT_FIELD_LAYOUT_REGIME


def _classifyLivestockSpecies(theAnimalName: str) -> str:
    """Map an animal name onto ``cattle``, ``sheep``, ``goat``, ``pig``, or ``other``."""
    myLower = (theAnimalName or "").strip().lower()
    if any(k in myLower for k in ("cow", "cattle", "ox", "bos", "bull")):
        return "cattle"
    if any(k in myLower for k in ("sheep", "ovis", "ewe", "ram", "lamb")):
        return "sheep"
    if any(k in myLower for k in ("goat", "capra", "kid", "billy", "nanny")):
        return "goat"
    if any(k in myLower for k in ("pig", "swine", "sus", "boar", "sow")):
        return "pig"
    return "other"


@dataclass
class LaSpeciesManagementSummary:
    """Household and shepherd labor disaggregation for one livestock species."""

    mAnimalName: str
    mSpeciesClass: str
    mAdults: float = 0.0
    mTotalHead: float = 0.0
    mHeadPerHousehold: float = 0.0
    mShepherdCapacity: float = 30.0
    mBaseHerdersRequired: float = 0.0
    mBrowsingRisk: float = 1.0
    mNaturalGrazingHa: float = 0.0

    def toDict(self) -> Dict:
        return {
            "animalName": self.mAnimalName,
            "speciesClass": self.mSpeciesClass,
            "adults": round(self.mAdults, 1),
            "totalHead": round(self.mTotalHead, 1),
            "headPerHousehold": round(self.mHeadPerHousehold, 2),
            "shepherdCapacity": round(self.mShepherdCapacity, 1),
            "baseHerdersRequired": round(self.mBaseHerdersRequired, 2),
            "browsingRisk": round(self.mBrowsingRisk, 2),
            "naturalGrazingHa": round(self.mNaturalGrazingHa, 2),
        }


@dataclass
class LaRegimeConflictSummary:
    """Unfenced crop–herd interface comparison under one spatial tenure/layout regime."""

    mRegimeKey: str
    mRegimeLabel: str
    mAnnualConflictPerimeterKm: float = 0.0
    mPerennialPerimeterKm: float = 0.0
    mTotalConflictPerimeterKm: float = 0.0
    mPeakVigilanceHerders: float = 0.0
    mRelativePerimeterPct: float = 100.0

    def toDict(self) -> Dict:
        return {
            "regimeKey": self.mRegimeKey,
            "regimeLabel": self.mRegimeLabel,
            "annualConflictPerimeterKm": round(self.mAnnualConflictPerimeterKm, 2),
            "perennialPerimeterKm": round(self.mPerennialPerimeterKm, 2),
            "totalConflictPerimeterKm": round(self.mTotalConflictPerimeterKm, 2),
            "peakVigilanceHerders": round(self.mPeakVigilanceHerders, 1),
            "relativePerimeterPct": round(self.mRelativePerimeterPct, 1),
        }


@dataclass
class LaMonthlyCropConflict:
    """Monthly crop vulnerability, vigilance labor, and transhumance pressure."""

    mMonthIndex: int
    mMonthName: str
    mAnnualVulnerability: float = 0.0
    mPerennialVulnerability: float = 0.0
    mCombinedVulnerability: float = 0.0
    mPasturePressureIndex: float = 1.0
    mVigilanceHerdersNeeded: float = 0.0
    mTranshumancePressure: float = 0.0
    mRecommendedStrategy: str = "Guarded Local Fallow"

    def toDict(self) -> Dict:
        return {
            "monthIndex": self.mMonthIndex,
            "month": self.mMonthName,
            "annualVulnerability": round(self.mAnnualVulnerability, 2),
            "perennialVulnerability": round(self.mPerennialVulnerability, 2),
            "combinedVulnerability": round(self.mCombinedVulnerability, 2),
            "pasturePressureIndex": round(self.mPasturePressureIndex, 2),
            "vigilanceHerdersNeeded": round(self.mVigilanceHerdersNeeded, 1),
            "transhumancePressure": round(self.mTranshumancePressure, 2),
            "recommendedStrategy": self.mRecommendedStrategy,
        }


@dataclass
class LaAgenticLandscapeResult:
    """Stage 1 settlement-level household, parcel, conflict, and transhumance report."""

    mHouseholdSize: float = DEFAULT_HOUSEHOLD_SIZE
    mFieldLayoutRegime: str = DEFAULT_FIELD_LAYOUT_REGIME
    mTargetParcelHa: float = DEFAULT_TARGET_PARCEL_HA

    mPopulation: int = 0
    mHouseholds: float = 0.0
    mWorkingAdults: float = 0.0

    mSownCroplandHa: float = 0.0
    mFallowCroplandHa: float = 0.0
    mPerennialCroplandHa: float = 0.0
    mTotalCroplandHa: float = 0.0
    mTotalGrazingHa: float = 0.0
    mSownHaPerHousehold: float = 0.0
    mTotalCropHaPerHousehold: float = 0.0
    mAnnualParcelCount: int = 0
    mPerennialParcelCount: int = 0
    mTotalParcelCount: int = 0
    mParcelsPerHousehold: float = 0.0
    mArableRingRadiusKm: float = 0.0

    mSpeciesSummaries: List[LaSpeciesManagementSummary] = field(default_factory=list)
    mBaseHerdersRequired: float = 0.0
    mPeakVigilanceHerders: float = 0.0
    mTotalPeakPastoralLabor: float = 0.0
    mPastoralLaborSharePct: float = 0.0
    mNonPastoralWorkingAdults: float = 0.0
    mHerdBrowsingRiskWeighted: float = 1.0

    mActiveConflictPerimeterKm: float = 0.0
    mPerennialEnclosurePerimeterKm: float = 0.0
    mRegimeComparison: List[LaRegimeConflictSummary] = field(default_factory=list)
    mBlockFallowPerimeterSavingsPct: float = 0.0

    mMonths: List[LaMonthlyCropConflict] = field(default_factory=list)
    mPeakConflictMonth: str = ""
    mPeakConflictScore: float = 0.0
    mTranshumanceMonths: List[str] = field(default_factory=list)
    mTranshumanceMonthCount: int = 0
    mTranshumanceRegimeLabel: str = "Local Sedentary"
    mSummaryNote: str = ""

    def toDict(self) -> Dict:
        return {
            "householdSize": round(self.mHouseholdSize, 2),
            "fieldLayoutRegime": self.mFieldLayoutRegime,
            "targetParcelHa": round(self.mTargetParcelHa, 2),
            "population": int(self.mPopulation),
            "households": round(self.mHouseholds, 1),
            "workingAdults": round(self.mWorkingAdults, 1),
            "sownCroplandHa": round(self.mSownCroplandHa, 2),
            "fallowCroplandHa": round(self.mFallowCroplandHa, 2),
            "perennialCroplandHa": round(self.mPerennialCroplandHa, 2),
            "totalCroplandHa": round(self.mTotalCroplandHa, 2),
            "totalGrazingHa": round(self.mTotalGrazingHa, 2),
            "sownHaPerHousehold": round(self.mSownHaPerHousehold, 2),
            "totalCropHaPerHousehold": round(self.mTotalCropHaPerHousehold, 2),
            "annualParcelCount": int(self.mAnnualParcelCount),
            "perennialParcelCount": int(self.mPerennialParcelCount),
            "totalParcelCount": int(self.mTotalParcelCount),
            "parcelsPerHousehold": round(self.mParcelsPerHousehold, 2),
            "arableRingRadiusKm": round(self.mArableRingRadiusKm, 2),
            "speciesSummaries": [s.toDict() for s in self.mSpeciesSummaries],
            "baseHerdersRequired": round(self.mBaseHerdersRequired, 1),
            "peakVigilanceHerders": round(self.mPeakVigilanceHerders, 1),
            "totalPeakPastoralLabor": round(self.mTotalPeakPastoralLabor, 1),
            "pastoralLaborSharePct": round(self.mPastoralLaborSharePct, 1),
            "nonPastoralWorkingAdults": round(self.mNonPastoralWorkingAdults, 1),
            "herdBrowsingRiskWeighted": round(self.mHerdBrowsingRiskWeighted, 2),
            "activeConflictPerimeterKm": round(self.mActiveConflictPerimeterKm, 2),
            "perennialEnclosurePerimeterKm": round(self.mPerennialEnclosurePerimeterKm, 2),
            "regimeComparison": [r.toDict() for r in self.mRegimeComparison],
            "blockFallowPerimeterSavingsPct": round(self.mBlockFallowPerimeterSavingsPct, 1),
            "months": [m.toDict() for m in self.mMonths],
            "peakConflictMonth": self.mPeakConflictMonth,
            "peakConflictScore": round(self.mPeakConflictScore, 2),
            "transhumanceMonths": list(self.mTranshumanceMonths),
            "transhumanceMonthCount": int(self.mTranshumanceMonthCount),
            "transhumanceRegimeLabel": self.mTranshumanceRegimeLabel,
            "summaryNote": self.mSummaryNote,
        }


def _parcelPerimeterKm(theParcelHa: float) -> float:
    """Perimeter (km) of a rectangular ~2:1 ard-plough parcel of ``theParcelHa`` hectares."""
    if theParcelHa <= 0.0:
        return 0.0
    return 4.0 * math.sqrt(theParcelHa * 10000.0) * STRIP_PERIMETER_FACTOR / 1000.0


def _computeRegimeComparison(
    theAnnualSownHa: float,
    thePerennialHa: float,
    theTargetParcelHa: float,
    theHerdPresenceFactor: float,
    theWeightedBrowsingRisk: float,
) -> Tuple[List[LaRegimeConflictSummary], float]:
    """
    Estimate annual crop–herd conflict perimeters across the three spatial regimes.

    Scattered strips expose perimeter linearly with parcel count ``N``;
    block-fallow consolidates sown cropland into one contiguous sector whose
    interface grows only with ``sqrt(area)``; generational rings fall in between.
    """
    myPerimPerParcelKm = _parcelPerimeterKm(theTargetParcelHa)
    myAnnualSownParcels = (theAnnualSownHa / theTargetParcelHa) if theAnnualSownHa > 0.0 else 0.0
    myPerennialParcels = (thePerennialHa / theTargetParcelHa) if thePerennialHa > 0.0 else 0.0

    myPerennialKm = myPerennialParcels * myPerimPerParcelKm * PERENNIAL_EXPOSED_FRACTION
    myScatteredAnnualKm = myAnnualSownParcels * myPerimPerParcelKm * SCATTERED_EXPOSED_FRACTION

    if theAnnualSownHa > 0.0:
        # Outer boundary of contiguous sown sector + sown/fallow dividing frontier
        myRawBlockKm = 4.35 * math.sqrt(theAnnualSownHa * 10000.0) / 1000.0
        # Guard tiny 1–2 parcel edge cases so block consolidation never exceeds scattered
        myBlockAnnualKm = min(myRawBlockKm, myScatteredAnnualKm * 0.55)
    else:
        myBlockAnnualKm = 0.0

    # Generational concentric rings: inner core consolidated, outer ring fragmented
    myGenerationalAnnualKm = 0.52 * myScatteredAnnualKm + 0.48 * myBlockAnnualKm

    myRawMap = {
        "scattered": myScatteredAnnualKm,
        "generational": myGenerationalAnnualKm,
        "block_fallow": myBlockAnnualKm,
    }
    myScatteredTotal = myScatteredAnnualKm + myPerennialKm
    mySummaries: List[LaRegimeConflictSummary] = []

    for myKey in VALID_FIELD_LAYOUT_REGIMES:
        myAnnualKm = myRawMap[myKey]
        myTotalKm = myAnnualKm + myPerennialKm
        # Peak vigilance guards required at max annual + perennial exposure
        myEffectiveKm = myAnnualKm * 1.0 + myPerennialKm * 0.85
        myVigilanceHerders = (
            (myEffectiveKm / VIGILANCE_KM_PER_GUARD) * theHerdPresenceFactor * theWeightedBrowsingRisk
        )
        myRelPct = (100.0 * myTotalKm / myScatteredTotal) if myScatteredTotal > 0.0 else 100.0
        mySummaries.append(
            LaRegimeConflictSummary(
                mRegimeKey=myKey,
                mRegimeLabel=REGIME_LABELS[myKey],
                mAnnualConflictPerimeterKm=myAnnualKm,
                mPerennialPerimeterKm=myPerennialKm,
                mTotalConflictPerimeterKm=myTotalKm,
                mPeakVigilanceHerders=myVigilanceHerders,
                mRelativePerimeterPct=myRelPct,
            )
        )

    myBlockTotal = myBlockAnnualKm + myPerennialKm
    mySavingsPct = (
        max(0.0, 100.0 * (1.0 - myBlockTotal / myScatteredTotal))
        if myScatteredTotal > 0.0
        else 0.0
    )
    return mySummaries, mySavingsPct


def analyzeAgenticLandscape(theModel: "LaModel") -> LaAgenticLandscapeResult:
    """
    Compute household, parcel, shepherd labor, unfenced crop-edge conflict,
    and 12-month transhumance pressure diagnostics for ``theModel``.
    """
    from la.lib.lautils import LaUtils

    myHouseholdSize = max(2.0, min(20.0, float(getattr(theModel, "mHouseholdSize", DEFAULT_HOUSEHOLD_SIZE) or DEFAULT_HOUSEHOLD_SIZE)))
    myTargetParcelHa = max(0.10, min(5.0, float(getattr(theModel, "mTargetParcelHa", DEFAULT_TARGET_PARCEL_HA) or DEFAULT_TARGET_PARCEL_HA)))
    myRegime = normalizeFieldLayoutRegime(getattr(theModel, "mFieldLayoutRegime", DEFAULT_FIELD_LAYOUT_REGIME))

    myPop = max(0, int(getattr(theModel, "mPopulation", 0) or 0))
    myHouseholds = myPop / myHouseholdSize if myPop > 0 else 0.0
    myWorkingAdults = myPop * WORKING_ADULT_FRACTION

    myCropsTotalMap = getattr(theModel, "mAreaTargetsCropsMap", {}) or {}
    mySownMap = getattr(theModel, "mAreaTargetsCropsSownMap", {}) or {}
    myFallowMap = getattr(theModel, "mAreaTargetsCropsFallowMap", {}) or {}

    myAnnualSownHa = 0.0
    myPerennialHa = 0.0
    myFallowHa = 0.0
    myTotalCropHa = 0.0

    for myCropGuid, myTotHa in myCropsTotalMap.items():
        if myCropGuid == "CommonTarget":
            continue
        myTot = max(0.0, float(myTotHa or 0.0))
        mySown = max(0.0, float(mySownMap.get(myCropGuid, myTot) or 0.0))
        myFallow = max(0.0, float(myFallowMap.get(myCropGuid, max(0.0, myTot - mySown)) or 0.0))
        myCrop = LaUtils.getCrop(myCropGuid)
        myGroup = classifyCropGroup(myCrop.name if myCrop is not None else myCropGuid)

        myTotalCropHa += myTot
        myFallowHa += myFallow
        if myGroup == "perennial":
            myPerennialHa += mySown
        else:
            myAnnualSownHa += mySown

    myTotalSownHa = myAnnualSownHa + myPerennialHa
    myAnnualCroplandHa = myAnnualSownHa + myFallowHa
    myAnnualParcelCount = int(round(myAnnualCroplandHa / myTargetParcelHa)) if myAnnualCroplandHa > 0.0 else 0
    if myAnnualCroplandHa > 0.0 and myAnnualParcelCount == 0:
        myAnnualParcelCount = 1
    myPerennialParcelCount = int(round(myPerennialHa / myTargetParcelHa)) if myPerennialHa > 0.0 else 0
    if myPerennialHa > 0.0 and myPerennialParcelCount == 0:
        myPerennialParcelCount = 1
    myTotalParcelCount = myAnnualParcelCount + myPerennialParcelCount

    # Equivalent arable-ring radius: sqrt(totalCroplandHa * 10000 / pi) in km
    myArableRingRadiusKm = math.sqrt(myTotalCropHa * 10000.0 / math.pi) / 1000.0 if myTotalCropHa > 0.0 else 0.0

    # Livestock & shepherd labor breakdown
    myAnimalsAreaMap = getattr(theModel, "mAreaTargetsAnimalsMap", {}) or {}
    myHerdMap = getattr(theModel, "mAnimalHerdMap", {}) or {}
    myUsedFallbackHerd = not bool(myHerdMap) and bool(myAnimalsAreaMap)

    mySpeciesSummaries: List[LaSpeciesManagementSummary] = []
    myTotalGrazingHa = 0.0
    myBaseHerders = 0.0
    myRiskNumerator = 0.0
    myRiskWeightSum = 0.0

    myAnimalGuids = set(myAnimalsAreaMap.keys()) | set(myHerdMap.keys())
    for myGuid in sorted(myAnimalGuids):
        if myGuid == "CommonTarget":
            continue
        myAnimal = LaUtils.getAnimal(myGuid)
        myName = myAnimal.name if myAnimal is not None else str(myGuid)
        myClass = _classifyLivestockSpecies(myName)
        myGrazeHa = max(0.0, float(myAnimalsAreaMap.get(myGuid, 0.0) or 0.0))
        myTotalGrazingHa += myGrazeHa

        myHerdEntry = myHerdMap.get(myGuid, {})
        if myHerdEntry:
            myAdults = max(0.0, float(myHerdEntry.get("adults", 0.0) or 0.0))
            myOffspring = max(0.0, float(myHerdEntry.get("offspring", 0.0) or 0.0))
            myTotalHead = myAdults + myOffspring
        else:
            # AF-ID fallback when mAnimalHerdMap is empty
            myAdults = myGrazeHa * _FALLBACK_ADULTS_PER_HA.get(myClass, 4.0)
            myTotalHead = myAdults * 1.35

        myCapacity = SHEPHERD_CAPACITY_BY_SPECIES.get(myClass, 30.0)
        myRisk = SPECIES_BROWSING_RISK.get(myClass, 1.0)
        myHerders = (myAdults / myCapacity) if myCapacity > 0.0 else 0.0
        myHeadPerHousehold = (myTotalHead / myHouseholds) if myHouseholds > 0.0 else 0.0

        myBaseHerders += myHerders
        myWeight = max(myGrazeHa, myAdults * 0.1)
        myRiskNumerator += myRisk * myWeight
        myRiskWeightSum += myWeight

        mySpeciesSummaries.append(
            LaSpeciesManagementSummary(
                mAnimalName=myName,
                mSpeciesClass=myClass,
                mAdults=myAdults,
                mTotalHead=myTotalHead,
                mHeadPerHousehold=myHeadPerHousehold,
                mShepherdCapacity=myCapacity,
                mBaseHerdersRequired=myHerders,
                mBrowsingRisk=myRisk,
                mNaturalGrazingHa=myGrazeHa,
            )
        )

    myWeightedRisk = (myRiskNumerator / myRiskWeightSum) if myRiskWeightSum > 0.0 else 1.0
    # Scales presence smoothly from small village holdings (~1 herder / ~30 ha)
    # up to catchment-saturating herds (~15+ herders or >=400 ha pasture)
    myHerdPresence = min(
        1.0,
        max(
            myBaseHerders / 15.0,
            myTotalGrazingHa / 400.0,
            0.15 if myTotalGrazingHa > 0.0 else 0.0,
        ),
    )
    if myTotalGrazingHa <= 0.0 and myBaseHerders <= 0.0:
        myHerdPresence = 0.0

    myRegimeSummaries, myBlockSavingsPct = _computeRegimeComparison(
        theAnnualSownHa=myAnnualSownHa,
        thePerennialHa=myPerennialHa,
        theTargetParcelHa=myTargetParcelHa,
        theHerdPresenceFactor=myHerdPresence,
        theWeightedBrowsingRisk=myWeightedRisk,
    )
    myActiveRegimeSummary = next(r for r in myRegimeSummaries if r.mRegimeKey == myRegime)

    # Monthly conflict & transhumance coupled to LaSeasonalCalendarResult
    mySeasonal = getattr(theModel, "mSeasonalCalendar", None)
    mySeasonalMonths = getattr(mySeasonal, "mMonths", []) if mySeasonal is not None else []
    mySteadyPastureHa = float(getattr(mySeasonal, "mSteadyStatePastureHa", 0.0) or 0.0) if mySeasonal is not None else 0.0

    mySownDenom = myTotalSownHa if myTotalSownHa > 0.0 else 1.0
    myAnnualShare = myAnnualSownHa / mySownDenom
    myPerennialShare = myPerennialHa / mySownDenom
    myCommuteFactor = min(1.0, myArableRingRadiusKm / ARABLE_COMMUTE_THRESHOLD_KM)

    myMonths: List[LaMonthlyCropConflict] = []
    myPeakConflictMonth = MONTH_NAMES[0]
    myPeakConflictScore = -1.0
    myPeakVigilanceHerders = 0.0
    myTranshumanceMonths: List[str] = []

    for idx in range(12):
        myMonthName = MONTH_NAMES[idx]
        myAnnualVuln = ANNUAL_CROP_VULNERABILITY[idx] if myAnnualSownHa > 0.0 else 0.0
        myPerennialVuln = PERENNIAL_CROP_VULNERABILITY[idx] if myPerennialHa > 0.0 else 0.0
        myCombinedVuln = myAnnualShare * myAnnualVuln + myPerennialShare * myPerennialVuln

        myEffectiveKm = (
            myActiveRegimeSummary.mAnnualConflictPerimeterKm * myAnnualVuln
            + myActiveRegimeSummary.mPerennialPerimeterKm * myPerennialVuln
        )
        myMonthVigilance = (
            (myEffectiveKm / VIGILANCE_KM_PER_GUARD) * myHerdPresence * myWeightedRisk
        )
        myPeakVigilanceHerders = max(myPeakVigilanceHerders, myMonthVigilance)

        myPastureIdx = 1.0
        myMonthPastureHa = 0.0
        myMonthStubbleMCal = 0.0
        if idx < len(mySeasonalMonths):
            mySM = mySeasonalMonths[idx]
            myPastureIdx = float(getattr(mySM, "mPastureProductivityIndex", 1.0) or 1.0)
            myMonthPastureHa = float(getattr(mySM, "mEffectivePastureHaNeeded", 0.0) or 0.0)
            myMonthStubbleMCal = float(getattr(mySM, "mFallowStubbleSupplyMCal", 0.0) or 0.0)

        if mySteadyPastureHa > 0.0 and myMonthPastureHa > 0.0:
            myPasturePush = min(1.0, max(0.0, (myMonthPastureHa / mySteadyPastureHa - 0.70) / 1.30))
        else:
            myPasturePush = 0.0

        myVigilanceStrain = (
            min(1.0, myMonthVigilance / max(myWorkingAdults * 0.25, 1.0))
            if myWorkingAdults > 0.0
            else 0.0
        )

        # Strong valley-floor pull-back when post-harvest cereal stubble is open (Jul–Sep)
        myStubblePullback = -0.30 if (myAnnualVuln <= 0.05 and myMonthStubbleMCal > 0.0) else 0.0

        myRawPressure = (
            0.42 * (myCombinedVuln * myHerdPresence)
            + 0.25 * (myCommuteFactor * myHerdPresence)
            + 0.20 * myPasturePush
            + 0.13 * myVigilanceStrain
            + myStubblePullback
        )
        myPressure = max(0.0, min(1.0, myRawPressure))

        if myAnnualVuln <= 0.10 and myMonthStubbleMCal > 0.0 and myPressure < TRANSHUMANCE_PRESSURE_THRESHOLD:
            myStrategy = "Valley Floor / Stubble"
        elif myPressure >= TRANSHUMANCE_PRESSURE_THRESHOLD:
            myStrategy = "Hill / Steppe Transhumance"
            myTranshumanceMonths.append(myMonthName)
        else:
            myStrategy = "Guarded Local Fallow"

        if myPressure > myPeakConflictScore:
            myPeakConflictScore = myPressure
            myPeakConflictMonth = myMonthName

        myMonths.append(
            LaMonthlyCropConflict(
                mMonthIndex=idx,
                mMonthName=myMonthName,
                mAnnualVulnerability=myAnnualVuln,
                mPerennialVulnerability=myPerennialVuln,
                mCombinedVulnerability=myCombinedVuln,
                mPasturePressureIndex=myPastureIdx,
                mVigilanceHerdersNeeded=myMonthVigilance,
                mTranshumancePressure=myPressure,
                mRecommendedStrategy=myStrategy,
            )
        )

    myTranshumanceCount = len(myTranshumanceMonths)
    if myTranshumanceCount == 0:
        myTranshumanceRegime = "Local Sedentary"
    elif myTranshumanceCount <= 4:
        myTranshumanceRegime = "Seasonal Valley-Hill Transhumance"
    else:
        myTranshumanceRegime = "Extended Transhumance / Satellite Hamlets"

    myTotalPeakLabor = myBaseHerders + myPeakVigilanceHerders
    myLaborSharePct = min(100.0, 100.0 * myTotalPeakLabor / myWorkingAdults) if myWorkingAdults > 0.0 else 0.0
    myNonPastoralAdults = max(0.0, myWorkingAdults - myTotalPeakLabor)

    myNoteParts = [
        f"{myHouseholds:.1f} households (~{myWorkingAdults:.0f} working adults) manage "
        f"{myTotalParcelCount:,} field parcels (~{myTargetParcelHa:.2f} ha each; "
        f"arable ring radius {myArableRingRadiusKm:.2f} km).",
        f"Active '{REGIME_LABELS[myRegime]}' layout exposes {myActiveRegimeSummary.mTotalConflictPerimeterKm:.1f} km "
        f"of unfenced crop–herd interface (block-fallow cut: -{myBlockSavingsPct:.0f}%).",
        f"Transhumance regime: {myTranshumanceRegime} "
        f"({myTranshumanceCount} months >= {TRANSHUMANCE_PRESSURE_THRESHOLD:.2f}; peak in {myPeakConflictMonth} at {myPeakConflictScore:.2f}).",
    ]
    if myUsedFallbackHerd:
        myNoteParts.append(
            "Note: Animals-First Include-Dairy does not compute explicit herd head counts; "
            "shepherd counts are grazing-area estimates (run AF-DS or PF-DS for demographic head counts)."
        )

    return LaAgenticLandscapeResult(
        mHouseholdSize=myHouseholdSize,
        mFieldLayoutRegime=myRegime,
        mTargetParcelHa=myTargetParcelHa,
        mPopulation=myPop,
        mHouseholds=myHouseholds,
        mWorkingAdults=myWorkingAdults,
        mSownCroplandHa=myTotalSownHa,
        mFallowCroplandHa=myFallowHa,
        mPerennialCroplandHa=myPerennialHa,
        mTotalCroplandHa=myTotalCropHa,
        mTotalGrazingHa=myTotalGrazingHa,
        mSownHaPerHousehold=(myTotalSownHa / myHouseholds) if myHouseholds > 0.0 else 0.0,
        mTotalCropHaPerHousehold=(myTotalCropHa / myHouseholds) if myHouseholds > 0.0 else 0.0,
        mAnnualParcelCount=myAnnualParcelCount,
        mPerennialParcelCount=myPerennialParcelCount,
        mTotalParcelCount=myTotalParcelCount,
        mParcelsPerHousehold=(myTotalParcelCount / myHouseholds) if myHouseholds > 0.0 else 0.0,
        mArableRingRadiusKm=myArableRingRadiusKm,
        mSpeciesSummaries=mySpeciesSummaries,
        mBaseHerdersRequired=myBaseHerders,
        mPeakVigilanceHerders=myPeakVigilanceHerders,
        mTotalPeakPastoralLabor=myTotalPeakLabor,
        mPastoralLaborSharePct=myLaborSharePct,
        mNonPastoralWorkingAdults=myNonPastoralAdults,
        mHerdBrowsingRiskWeighted=myWeightedRisk,
        mActiveConflictPerimeterKm=myActiveRegimeSummary.mTotalConflictPerimeterKm,
        mPerennialEnclosurePerimeterKm=myActiveRegimeSummary.mPerennialPerimeterKm,
        mRegimeComparison=myRegimeSummaries,
        mBlockFallowPerimeterSavingsPct=myBlockSavingsPct,
        mMonths=myMonths,
        mPeakConflictMonth=myPeakConflictMonth,
        mPeakConflictScore=myPeakConflictScore,
        mTranshumanceMonths=myTranshumanceMonths,
        mTranshumanceMonthCount=myTranshumanceCount,
        mTranshumanceRegimeLabel=myTranshumanceRegime,
        mSummaryNote=" ".join(myNoteParts),
    )
