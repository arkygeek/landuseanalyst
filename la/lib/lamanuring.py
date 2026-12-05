"""
lamanuring.py — Fallow grazing manuring, intentional confinement (folding/penning),
species-specific soil physics (weed control, biological tillage, wet compaction),
seasonal ammonia volatilization, and dung fuel/temper diversion (no Qt, no GDAL).

Implements explicit livestock–crop nutrient & soil-management couplings grounded in
Near Eastern / Mediterranean ethnoarchaeology and geoarchaeology:
- Sheep/goat night folding (*folding*) vs. stall/corral penning vs. extensive grazing
- Cattle dung diversion for *tabun* fuel cakes and mudbrick/plaster temper (Miller 1984; Charles 1998)
- Seasonal $\text{NH}_3$ volatilization (high in hot dry Jul–Sep stubble; lowest in Oct–Nov pre-plough folding)
- Species differentiation: cattle wet-soil hoof compaction vs. pig rooting biological tillage & weed removal
- Inner-ring manuring halos (~0.45 km) vs. extensive outer cereal extensification (Wilkinson 1982; Styring et al. 2017)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from la.lib.lamodel import LaModel


DEFAULT_CONFINEMENT_STRATEGY = "night_folding"
DEFAULT_DUNG_DIVERSION_PCT = 50.0
DEFAULT_HOUSEHOLD_WOOD_FUEL_KG_YR = 2800.0
FUEL_SHARE_OF_DIVERTED_DUNG = 0.85
DUNG_TO_WOOD_MASS_RATIO = 0.82
DEFAULT_WOODLAND_YIELD_KG_PER_HA_YR = 1200.0

CONFINEMENT_STRATEGIES: Dict[str, str] = {
    "extensive_grazing": "Extensive / free fallow grazing",
    "night_folding": "Intentional night folding / hurdling",
    "stall_corral": "Stall / corral penning + inner-ring carting",
    "integrated_rooting_folding": "Post-harvest pig rooting + autumn folding",
}

_MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Monthly Southern Levantine dryland environmental schedules (index 0=Jan .. 11=Dec)
_MONTHLY_ENV: Tuple[Tuple[str, float, float, float], ...] = (
    # (season_tag, volatilization_base, wet_soil_factor, weed_season_weight)
    ("Wet Winter Fallow",      0.26, 1.00, 1.35),  # Jan
    ("Wet Winter Fallow",      0.26, 1.00, 1.35),  # Feb
    ("Moist Spring Fallow",    0.30, 0.85, 1.35),  # Mar
    ("Spring Peak Growth",     0.36, 0.45, 1.20),  # Apr
    ("Late Spring Drydown",    0.48, 0.15, 0.55),  # May
    ("Harvest / Early Stubble",0.58, 0.00, 0.55),  # Jun
    ("Hot Dry Stubble",        0.65, 0.00, 0.75),  # Jul
    ("Hot Dry Stubble",        0.65, 0.00, 0.75),  # Aug
    ("Late Dry Stubble",       0.58, 0.00, 0.75),  # Sep
    ("Autumn Pre-Plough",      0.26, 0.25, 0.95),  # Oct (ideal folding + ard incorporation)
    ("Autumn Plough / Sowing", 0.24, 0.50, 0.95),  # Nov (cool + immediate burial)
    ("Early Winter Rains",     0.26, 0.90, 1.30),  # Dec
)

# Species functional & excretory profiles (low-input Near Eastern landraces)
SPECIES_MANURE_PROFILES: Dict[str, Dict[str, object]] = {
    "cattle": {
        "dungDmKgPerHeadYr": 850.0,
        "faecalNFrac": 0.018,       # ~15.3 kg faecal N / adult eq / yr
        "urineNMultiplier": 0.85,   # +13.0 kg urine N
        "fuelCollectability": 0.85, # high: large wet pats ideal for dung cakes & temper
        "weedControlWeight": 0.65,
        "compactionIndex": 1.00,    # heavy hoof pressure on wet clay/loam
        "animalUnitWeight": 1.00,
        "spatialReach": "inner_mid",
    },
    "sheep": {
        "dungDmKgPerHeadYr": 150.0,
        "faecalNFrac": 0.024,       # ~3.6 kg faecal N / adult eq / yr
        "urineNMultiplier": 0.90,   # +3.2 kg urine N (stays in-situ when folded)
        "fuelCollectability": 0.35, # small dispersed pellets unless deeply penned
        "weedControlWeight": 1.00,  # close grazing suppresses fallow weeds effectively
        "compactionIndex": 0.25,
        "animalUnitWeight": 0.20,
        "spatialReach": "wide",
    },
    "goat": {
        "dungDmKgPerHeadYr": 140.0,
        "faecalNFrac": 0.023,
        "urineNMultiplier": 0.90,
        "fuelCollectability": 0.35,
        "weedControlWeight": 1.15,  # broadleaf + woody weed suppression
        "compactionIndex": 0.25,
        "animalUnitWeight": 0.18,
        "spatialReach": "wide",
    },
    "pig": {
        "dungDmKgPerHeadYr": 180.0,
        "faecalNFrac": 0.026,
        "urineNMultiplier": 0.95,
        "fuelCollectability": 0.15, # sloppy sty waste, unsuited for fuel cakes
        "weedControlWeight": 1.40,  # rooting destroys perennial rhizomes & larvae
        "compactionIndex": -0.45,   # negative = biological tillage / de-compaction
        "animalUnitWeight": 0.25,
        "spatialReach": "inner",
    },
    "other": {
        "dungDmKgPerHeadYr": 160.0,
        "faecalNFrac": 0.020,
        "urineNMultiplier": 0.85,
        "fuelCollectability": 0.35,
        "weedControlWeight": 0.75,
        "compactionIndex": 0.35,
        "animalUnitWeight": 0.25,
        "spatialReach": "wide",
    },
}

_STRATEGY_PARAMS: Dict[str, Dict[str, object]] = {
    "extensive_grazing": {
        "corralShare": {"cattle": 0.45, "sheep": 0.25, "goat": 0.25, "pig": 0.60, "other": 0.35},
        "volatilizationMod": 1.10,
        "weedMod": 0.80,
        "cattleCompactionExposure": 1.00,
        "pigTillageAccess": 0.35,
        "foldingFocusBoost": 0.75,
    },
    "night_folding": {
        "corralShare": {"cattle": 0.65, "sheep": 0.15, "goat": 0.15, "pig": 0.60, "other": 0.30},
        "volatilizationMod": 0.85,
        "weedMod": 1.25,
        "cattleCompactionExposure": 0.85,
        "pigTillageAccess": 0.40,
        "foldingFocusBoost": 1.15,
    },
    "stall_corral": {
        "corralShare": {"cattle": 0.88, "sheep": 0.72, "goat": 0.72, "pig": 0.82, "other": 0.75},
        "volatilizationMod": 0.90,
        "weedMod": 0.65,
        "cattleCompactionExposure": 0.35,  # mostly penned off wet fields
        "pigTillageAccess": 0.25,
        "foldingFocusBoost": 0.55,
    },
    "integrated_rooting_folding": {
        "corralShare": {"cattle": 0.65, "sheep": 0.15, "goat": 0.15, "pig": 0.30, "other": 0.30},
        "volatilizationMod": 0.72,        # pig rooting + autumn plough cuts NH3 loss
        "weedMod": 1.38,
        "cattleCompactionExposure": 0.75,
        "pigTillageAccess": 1.00,
        "foldingFocusBoost": 1.20,
    },
}


def normalizeConfinementStrategy(theStrategy: str) -> str:
    """Normalize a confinement/manuring strategy key safely."""
    myKey = str(theStrategy or DEFAULT_CONFINEMENT_STRATEGY).strip().lower()
    if myKey in CONFINEMENT_STRATEGIES:
        return myKey
    return DEFAULT_CONFINEMENT_STRATEGY


@dataclass
class LaSpeciesManureBreakdown:
    """Annual excreta, fuel diversion, N delivery, weed & compaction profile for one species."""

    mAnimalName: str
    mSpeciesGroup: str
    mHeadCount: float = 0.0
    mGrossDungDmKg: float = 0.0
    mDivertedFuelTemperKg: float = 0.0
    mFieldAvailableNKg: float = 0.0
    mOffsiteLostNKg: float = 0.0
    mVolatilizedNKg: float = 0.0
    mWeedContribution: float = 0.0
    mCompactionEffect: float = 0.0
    mSpatialReach: str = "wide"

    def toDict(self) -> Dict:
        return {
            "animalName": self.mAnimalName,
            "speciesGroup": self.mSpeciesGroup,
            "headCount": round(self.mHeadCount, 1),
            "grossDungDmKg": round(self.mGrossDungDmKg, 1),
            "divertedFuelTemperKg": round(self.mDivertedFuelTemperKg, 1),
            "fieldAvailableNKg": round(self.mFieldAvailableNKg, 1),
            "offsiteLostNKg": round(self.mOffsiteLostNKg, 1),
            "volatilizedNKg": round(self.mVolatilizedNKg, 1),
            "weedContribution": round(self.mWeedContribution, 3),
            "compactionEffect": round(self.mCompactionEffect, 3),
            "spatialReach": self.mSpatialReach,
        }


@dataclass
class LaMonthlyManureProfile:
    """Monthly manuring retention, volatilization, transhumance export, weed & compaction."""

    mMonthIndex: int
    mMonthName: str
    mSeasonTag: str
    mLocalResidenceFrac: float = 0.85
    mRetainedFieldNKg: float = 0.0
    mVolatilizedNKg: float = 0.0
    mOffsiteLostNKg: float = 0.0
    mDivertedFuelKg: float = 0.0
    mWeedSuppressionIndex: float = 0.0
    mWetCompactionRisk: float = 0.0

    def toDict(self) -> Dict:
        return {
            "monthIndex": int(self.mMonthIndex),
            "month": self.mMonthName,
            "seasonTag": self.mSeasonTag,
            "localResidenceFrac": round(self.mLocalResidenceFrac, 3),
            "retainedFieldNKg": round(self.mRetainedFieldNKg, 1),
            "volatilizedNKg": round(self.mVolatilizedNKg, 1),
            "offsiteLostNKg": round(self.mOffsiteLostNKg, 1),
            "divertedFuelKg": round(self.mDivertedFuelKg, 1),
            "weedSuppressionIndex": round(self.mWeedSuppressionIndex, 3),
            "wetCompactionRisk": round(self.mWetCompactionRisk, 3),
        }


@dataclass
class LaFallowManuringResult:
    """Settlement-scale fallow grazing manuring, confinement, compaction, and dung-diversion summary."""

    mConfinementStrategy: str = DEFAULT_CONFINEMENT_STRATEGY
    mConfinementLabel: str = CONFINEMENT_STRATEGIES[DEFAULT_CONFINEMENT_STRATEGY]
    mDungDiversionPct: float = DEFAULT_DUNG_DIVERSION_PCT
    mFallowHa: float = 0.0
    mCerealSownHa: float = 0.0
    mFallowGrazingUtilPct: float = 0.0
    mHouseholdCount: float = 1.0

    mGrossDungDmKg: float = 0.0
    mDivertedFuelTemperKg: float = 0.0
    mDivertedKgPerHousehold: float = 0.0

    mGrossExcretedNKg: float = 0.0
    mOffsiteTranshumanceLostNKg: float = 0.0
    mDivertedDungNKg: float = 0.0
    mVolatilizedLostNKg: float = 0.0
    mDirectFallowFoldingNKg: float = 0.0
    mInnerHaloCartedNKg: float = 0.0
    mNetFieldManureNKg: float = 0.0
    mNetManureNKgPerFallowHa: float = 0.0
    mNetManureNKgPerCerealHa: float = 0.0
    mInnerHaloNKgPerHa: float = 0.0

    mWeedSuppressionScore: float = 0.0
    mEstimatedWeedingHoursSaved: float = 0.0
    mSoilCompactionRisk: float = 0.0
    mCompactionRiskLevel: str = "Low"
    mPigTillageOffset: float = 0.0
    mSoilPhysicalYieldMult: float = 1.0

    # Manure-to-woodland fuel trade-off coupling
    mHouseholdWoodDemandKgYr: float = 0.0
    mWoodOffsetByDungKgYr: float = 0.0
    mFuelDemandMetByDungPct: float = 0.0
    mNetWoodHarvestKgYr: float = 0.0
    mWoodlandSavedHaYr: float = 0.0
    mWoodlandRequiredHaYr: float = 0.0
    mNitrogenSacrificedPerWoodHaKg: float = 0.0

    mSpeciesBreakdown: List[LaSpeciesManureBreakdown] = field(default_factory=list)
    mMonths: List[LaMonthlyManureProfile] = field(default_factory=list)
    mSummaryNote: str = ""

    def toDict(self) -> Dict:
        return {
            "confinementStrategy": self.mConfinementStrategy,
            "confinementLabel": self.mConfinementLabel,
            "dungDiversionPct": round(self.mDungDiversionPct, 1),
            "fallowHa": round(self.mFallowHa, 2),
            "cerealSownHa": round(self.mCerealSownHa, 2),
            "fallowGrazingUtilPct": round(self.mFallowGrazingUtilPct, 1),
            "householdCount": round(self.mHouseholdCount, 1),
            "grossDungDmKg": round(self.mGrossDungDmKg, 1),
            "divertedFuelTemperKg": round(self.mDivertedFuelTemperKg, 1),
            "divertedKgPerHousehold": round(self.mDivertedKgPerHousehold, 1),
            "grossExcretedNKg": round(self.mGrossExcretedNKg, 1),
            "offsiteTranshumanceLostNKg": round(self.mOffsiteTranshumanceLostNKg, 1),
            "divertedDungNKg": round(self.mDivertedDungNKg, 1),
            "volatilizedLostNKg": round(self.mVolatilizedLostNKg, 1),
            "directFallowFoldingNKg": round(self.mDirectFallowFoldingNKg, 1),
            "innerHaloCartedNKg": round(self.mInnerHaloCartedNKg, 1),
            "netFieldManureNKg": round(self.mNetFieldManureNKg, 1),
            "netManureNKgPerFallowHa": round(self.mNetManureNKgPerFallowHa, 2),
            "netManureNKgPerCerealHa": round(self.mNetManureNKgPerCerealHa, 2),
            "innerHaloNKgPerHa": round(self.mInnerHaloNKgPerHa, 2),
            "weedSuppressionScore": round(self.mWeedSuppressionScore, 3),
            "estimatedWeedingHoursSaved": round(self.mEstimatedWeedingHoursSaved, 1),
            "soilCompactionRisk": round(self.mSoilCompactionRisk, 3),
            "compactionRiskLevel": self.mCompactionRiskLevel,
            "pigTillageOffset": round(self.mPigTillageOffset, 3),
            "soilPhysicalYieldMult": round(self.mSoilPhysicalYieldMult, 3),
            "householdWoodDemandKgYr": round(self.mHouseholdWoodDemandKgYr, 1),
            "woodOffsetByDungKgYr": round(self.mWoodOffsetByDungKgYr, 1),
            "fuelDemandMetByDungPct": round(self.mFuelDemandMetByDungPct, 1),
            "netWoodHarvestKgYr": round(self.mNetWoodHarvestKgYr, 1),
            "woodlandSavedHaYr": round(self.mWoodlandSavedHaYr, 2),
            "woodlandRequiredHaYr": round(self.mWoodlandRequiredHaYr, 2),
            "nitrogenSacrificedPerWoodHaKg": round(self.mNitrogenSacrificedPerWoodHaKg, 2),
            "speciesBreakdown": [s.toDict() for s in self.mSpeciesBreakdown],
            "months": [m.toDict() for m in self.mMonths],
            "summaryNote": self.mSummaryNote,
        }


def _classifySpecies(theName: str) -> str:
    myLower = str(theName or "").lower()
    if any(k in myLower for k in ("cattle", "cow", "ox", "bull", "bos")):
        return "cattle"
    if any(k in myLower for k in ("goat", "capra")):
        return "goat"
    if any(k in myLower for k in ("sheep", "ovis", "ewe", "ram")):
        return "sheep"
    if any(k in myLower for k in ("pig", "swine", "boar", "sus")):
        return "pig"
    return "other"


def _residenceFromStrategy(theCalendarStrategy: str, theSpeciesGroup: str) -> float:
    """Fraction of the month livestock remain on local catchment/stubble rather than offsite steppe/hills."""
    if theSpeciesGroup == "pig":
        return 0.96
    if theSpeciesGroup == "cattle":
        if theCalendarStrategy == "Hill / Steppe Transhumance":
            return 0.58
        if theCalendarStrategy == "Guarded Local Fallow":
            return 0.86
        return 0.96
    # Sheep, goats & other herding species move offsite during transhumance months
    if theCalendarStrategy == "Hill / Steppe Transhumance":
        return 0.22
    if theCalendarStrategy == "Guarded Local Fallow":
        return 0.78
    return 0.95


def analyzeFallowManuring(theModel: "LaModel") -> LaFallowManuringResult:
    """
    Compute species-specific fallow grazing manuring, intentional confinement/folding N,
    seasonal NH3 volatilization, wet-soil compaction vs. pig rooting, weed suppression,
    and household dung fuel/temper diversion from an already-solved ``LaModel``.
    """
    from la.lib.laagronomy import classifyCropGroup
    from la.lib.lautils import LaUtils

    myStrategyKey = normalizeConfinementStrategy(
        getattr(theModel, "mConfinementStrategy", DEFAULT_CONFINEMENT_STRATEGY)
    )
    myStrategyLabel = CONFINEMENT_STRATEGIES[myStrategyKey]
    myParams = _STRATEGY_PARAMS[myStrategyKey]
    myDiversionPct = max(
        0.0,
        min(
            100.0,
            float(getattr(theModel, "mDungDiversionPct", DEFAULT_DUNG_DIVERSION_PCT) or 0.0),
        ),
    )
    myDiversionFrac = myDiversionPct / 100.0

    myAgentic = getattr(theModel, "mAgenticLandscape", None)
    mySoil = getattr(theModel, "mSoilFertility", None)

    myFallowHa = float(
        sum((getattr(theModel, "mAreaTargetsCropsFallowMap", {}) or {}).values())
    )
    if myFallowHa <= 0.0 and mySoil is not None:
        myFallowHa = float(getattr(mySoil, "mTotalFallowHa", 0.0) or 0.0)

    myCerealSownHa = 0.0
    if mySoil is not None:
        myCerealSownHa = float(getattr(mySoil, "mCerealSownHa", 0.0) or 0.0)
    else:
        for myGuid, mySownVal in (getattr(theModel, "mAreaTargetsCropsSownMap", {}) or {}).items():
            myCrop = LaUtils.getCrop(myGuid)
            myName = myCrop.name if myCrop else str(myGuid)
            if classifyCropGroup(myName) == "cereal":
                myCerealSownHa += float(mySownVal or 0.0)

    myPopulation = max(1, int(getattr(theModel, "mPopulation", 100) or 100))
    myHouseholdSize = max(2.0, min(20.0, float(getattr(theModel, "mHouseholdSize", 6.0) or 6.0)))
    myHouseholdCount = max(1.0, myPopulation / myHouseholdSize)

    myFallowPool = float(getattr(theModel, "mFallowMCalPool", 0.0) or 0.0)
    myFallowAllocated = float(getattr(theModel, "mFallowMCalAllocated", 0.0) or 0.0)
    myFallowUtilFrac = min(1.0, myFallowAllocated / myFallowPool) if myFallowPool > 0.0 else 0.0

    # Collect species herds from Stage 1 mAgenticLandscape (which already resolves
    # AF-ID grazing-area fallback) or directly from mAnimalHerdMap.
    myHerds: List[Tuple[str, str, float, float]] = []  # (name, class, effectiveHead, displayHead)
    if myAgentic is not None and getattr(myAgentic, "mSpeciesSummaries", None):
        for mySp in myAgentic.mSpeciesSummaries:
            myAdults = float(getattr(mySp, "mAdults", 0.0) or 0.0)
            myTot = float(getattr(mySp, "mTotalHead", 0.0) or 0.0)
            myEff = myAdults + 0.55 * max(0.0, myTot - myAdults) if myAdults > 0.0 else 0.75 * myTot
            if myEff > 0.0:
                myHerds.append((
                    mySp.mAnimalName,
                    mySp.mSpeciesClass if mySp.mSpeciesClass in SPECIES_MANURE_PROFILES else _classifySpecies(mySp.mAnimalName),
                    myEff,
                    myTot if myTot > 0.0 else myAdults,
                ))
    else:
        for myGuid, myData in (getattr(theModel, "mAnimalHerdMap", {}) or {}).items():
            myAnimal = LaUtils.getAnimal(myGuid)
            myName = myAnimal.name if myAnimal else str(myGuid)
            myAdults = float(myData.get("adults", 0.0) or 0.0)
            myOff = float(myData.get("offspring", 0.0) or 0.0)
            myEff = myAdults + 0.55 * myOff
            if myEff > 0.0:
                myHerds.append((myName, _classifySpecies(myName), myEff, myAdults + myOff))

    # Monthly residence strategies from Stage 1 calendar
    myMonthStrategies: List[str] = ["Guarded Local Fallow"] * 12
    if myAgentic is not None and getattr(myAgentic, "mMonths", None) and len(myAgentic.mMonths) == 12:
        myMonthStrategies = [str(m.mRecommendedStrategy) for m in myAgentic.mMonths]

    # When fallow pool has zero caloric allocation (e.g. AF-ID fallback or explicit zero),
    # intentional confinement still deposits manure if fallow cropland exists, scaled by
    # strategy focus.
    myActiveFallowScale = (
        max(0.25, 0.35 + 0.65 * myFallowUtilFrac)
        if myFallowHa > 0.0
        else 0.0
    )

    myResult = LaFallowManuringResult(
        mConfinementStrategy=myStrategyKey,
        mConfinementLabel=myStrategyLabel,
        mDungDiversionPct=myDiversionPct,
        mFallowHa=myFallowHa,
        mCerealSownHa=myCerealSownHa,
        mFallowGrazingUtilPct=myFallowUtilFrac * 100.0,
        mHouseholdCount=myHouseholdCount,
    )

    myMonthBuckets = [
        {
            "season": _MONTHLY_ENV[i][0],
            "resWeight": 0.0,
            "resWeightDenom": 0.0,
            "retainedN": 0.0,
            "volatilizedN": 0.0,
            "offsiteN": 0.0,
            "divertedKg": 0.0,
            "weedUnits": 0.0,
            "compactionUnits": 0.0,
            "pigUnits": 0.0,
        }
        for i in range(12)
    ]

    myTotalAuDaysFallow = 0.0
    myWeightedWeedUnits = 0.0
    myTotalPigTillageRaw = 0.0

    for myName, myClass, myEffHead, myDisplayHead in myHerds:
        myProf = SPECIES_MANURE_PROFILES.get(myClass, SPECIES_MANURE_PROFILES["other"])
        myDungPerYr = float(myProf["dungDmKgPerHeadYr"])
        myFaecalFrac = float(myProf["faecalNFrac"])
        myUrineMult = float(myProf["urineNMultiplier"])
        myCollectability = float(myProf["fuelCollectability"])
        myWeedWt = float(myProf["weedControlWeight"])
        myCompIdx = float(myProf["compactionIndex"])
        myAuWt = float(myProf["animalUnitWeight"])
        myCorralShare = float(myParams["corralShare"].get(myClass, 0.35))

        mySpGrossDung = myEffHead * myDungPerYr
        mySpDivertedKg = 0.0
        mySpFieldN = 0.0
        mySpOffsiteN = 0.0
        mySpVolatilizedN = 0.0
        mySpDirectFieldN = 0.0
        mySpHaloCartedN = 0.0
        mySpWeedSum = 0.0
        mySpCompSum = 0.0

        myMonthlyDung = mySpGrossDung / 12.0
        myMonthlyFaecalN = myMonthlyDung * myFaecalFrac
        myMonthlyUrineN = myMonthlyFaecalN * myUrineMult
        myMonthlyGrossN = myMonthlyFaecalN + myMonthlyUrineN

        for myMIdx in range(12):
            _tag, myVolBase, myWetFactor, myWeedSeason = _MONTHLY_ENV[myMIdx]
            myResFrac = _residenceFromStrategy(myMonthStrategies[myMIdx], myClass)

            myMonthBuckets[myMIdx]["resWeight"] += myResFrac * (myEffHead * myAuWt)
            myMonthBuckets[myMIdx]["resWeightDenom"] += (myEffHead * myAuWt)

            # Off-site export via transhumance
            myOffsiteN = myMonthlyGrossN * (1.0 - myResFrac)
            mySpOffsiteN += myOffsiteN
            myMonthBuckets[myMIdx]["offsiteN"] += myOffsiteN

            # On-catchment dung partitioning
            myLocalDung = myMonthlyDung * myResFrac
            myLocalFaecalN = myMonthlyFaecalN * myResFrac
            myLocalUrineN = myMonthlyUrineN * myResFrac

            myCorralFrac = myCorralShare
            myFieldFrac = 1.0 - myCorralFrac

            # Diverted dung (fuel cakes + mudbrick/plaster temper)
            myCollectableDung = myLocalDung * (
                myCorralFrac * myCollectability + myFieldFrac * 0.15 * myCollectability
            )
            myDivertedKg = myCollectableDung * myDiversionFrac
            myDivertedFaecalN = myDivertedKg * myFaecalFrac

            mySpDivertedKg += myDivertedKg
            myMonthBuckets[myMIdx]["divertedKg"] += myDivertedKg

            # Remaining on-catchment N split between direct fallow grazing/folding and carted corral muck
            myFieldDroppedFaecalN = max(0.0, (myLocalFaecalN * myFieldFrac) - myLocalFaecalN * myFieldFrac * 0.15 * myCollectability * myDiversionFrac)
            myCorralRemainingFaecalN = max(0.0, (myLocalFaecalN * myCorralFrac) - (myDivertedFaecalN - (myLocalFaecalN * myFieldFrac - myFieldDroppedFaecalN)))
            # Keep exact mass conservation on faecal pool
            myRemainingLocalFaecalN = max(0.0, myLocalFaecalN - myDivertedFaecalN)
            myFieldShareOfRemaining = (
                myFieldDroppedFaecalN / (myFieldDroppedFaecalN + myCorralRemainingFaecalN)
                if (myFieldDroppedFaecalN + myCorralRemainingFaecalN) > 0.0
                else myFieldFrac
            )
            myDirectPoolN = myRemainingLocalFaecalN * myFieldShareOfRemaining + myLocalUrineN * (0.25 + 0.75 * myFieldFrac)
            myCartedPoolN = myRemainingLocalFaecalN * (1.0 - myFieldShareOfRemaining) + myLocalUrineN * (0.75 * myCorralFrac * 0.55)

            # Seasonal volatilization loss (higher on urine & dry summer surfaces; reduced by night folding & rooting/autumn plough)
            myVolRateField = min(0.75, myVolBase * float(myParams["volatilizationMod"]))
            myVolRateCarted = min(0.70, myVolBase * 0.82)

            myRetainedDirect = myDirectPoolN * (1.0 - myVolRateField) * myActiveFallowScale
            myRetainedCarted = myCartedPoolN * (1.0 - myVolRateCarted) * (1.0 if (myFallowHa + myCerealSownHa) > 0.0 else 0.0)
            myVolLost = (myDirectPoolN * myVolRateField * myActiveFallowScale) + (myCartedPoolN * myVolRateCarted)

            mySpDirectFieldN += myRetainedDirect
            mySpHaloCartedN += myRetainedCarted
            mySpFieldN += myRetainedDirect + myRetainedCarted
            mySpVolatilizedN += myVolLost

            myMonthBuckets[myMIdx]["retainedN"] += myRetainedDirect + myRetainedCarted
            myMonthBuckets[myMIdx]["volatilizedN"] += myVolLost

            # Weed suppression & physical soil compaction / biological tillage on fallow
            myFieldExposure = (myFieldFrac + (0.25 if myStrategyKey == "night_folding" and myClass in ("sheep", "goat") else 0.0)) * myResFrac
            if myFallowHa > 0.0:
                myMonthlyWeed = (myEffHead * myAuWt * myWeedWt * myWeedSeason * myFieldExposure * float(myParams["weedMod"])) / 12.0
                myMonthBuckets[myMIdx]["weedUnits"] += myMonthlyWeed
                mySpWeedSum += myMonthlyWeed
                myWeightedWeedUnits += myMonthlyWeed
                myTotalAuDaysFallow += (myEffHead * myAuWt * myResFrac) / 12.0

                if myCompIdx >= 0.0:
                    myExp = float(myParams["cattleCompactionExposure"]) if myClass == "cattle" else 1.0
                    myMonthlyComp = (myEffHead * myAuWt * myCompIdx * myWetFactor * myResFrac * (1.0 - 0.65 * myCorralFrac) * myExp) / 12.0
                    myMonthBuckets[myMIdx]["compactionUnits"] += myMonthlyComp
                    mySpCompSum += myMonthlyComp
                else:
                    # Pig biological tillage offsets surface compaction
                    myMonthlyPigTill = (myEffHead * myAuWt * abs(myCompIdx) * myResFrac * float(myParams["pigTillageAccess"])) / 12.0
                    myMonthBuckets[myMIdx]["pigUnits"] += myMonthlyPigTill
                    mySpCompSum -= myMonthlyPigTill
                    myTotalPigTillageRaw += myMonthlyPigTill

        myResult.mGrossDungDmKg += mySpGrossDung
        myResult.mDivertedFuelTemperKg += mySpDivertedKg
        myResult.mDivertedDungNKg += mySpDivertedKg * myFaecalFrac
        myResult.mGrossExcretedNKg += myEffHead * myDungPerYr * myFaecalFrac * (1.0 + myUrineMult)
        myResult.mOffsiteTranshumanceLostNKg += mySpOffsiteN
        myResult.mVolatilizedLostNKg += mySpVolatilizedN
        myResult.mDirectFallowFoldingNKg += mySpDirectFieldN
        myResult.mInnerHaloCartedNKg += mySpHaloCartedN
        myResult.mNetFieldManureNKg += mySpFieldN

        myResult.mSpeciesBreakdown.append(
            LaSpeciesManureBreakdown(
                mAnimalName=myName,
                mSpeciesGroup=myClass,
                mHeadCount=myDisplayHead,
                mGrossDungDmKg=mySpGrossDung,
                mDivertedFuelTemperKg=mySpDivertedKg,
                mFieldAvailableNKg=mySpFieldN,
                mOffsiteLostNKg=mySpOffsiteN,
                mVolatilizedNKg=mySpVolatilizedN,
                mWeedContribution=mySpWeedSum / max(myFallowHa, 1.0),
                mCompactionEffect=mySpCompSum / max(myFallowHa, 1.0),
                mSpatialReach=str(myProf["spatialReach"]),
            )
        )

    # Aggregate ecological/physical indices normalized by fallow hectares
    myFallowDenom = max(myFallowHa, 1.0)
    myPigOffset = min(0.55, myTotalPigTillageRaw / (myFallowDenom * 0.25)) if myFallowHa > 0.0 else 0.0
    myWeedRaw = (myWeightedWeedUnits * float(myParams["foldingFocusBoost"])) / (myFallowDenom * 1.1) if myFallowHa > 0.0 else 0.0
    myWeedScore = max(0.0, min(1.0, myWeedRaw))
    myResult.mWeedSuppressionScore = myWeedScore
    myResult.mEstimatedWeedingHoursSaved = myFallowHa * 18.0 * myWeedScore
    myResult.mPigTillageOffset = myPigOffset

    myTotalCompRaw = sum(b["compactionUnits"] for b in myMonthBuckets)
    myNetCompRaw = max(0.0, (myTotalCompRaw / (myFallowDenom * 0.45)) - myPigOffset * 0.65) if myFallowHa > 0.0 else 0.0
    myCompRisk = max(0.0, min(1.0, myNetCompRaw))
    myResult.mSoilCompactionRisk = myCompRisk
    if myCompRisk >= 0.55:
        myResult.mCompactionRiskLevel = "High"
    elif myCompRisk >= 0.25:
        myResult.mCompactionRiskLevel = "Moderate"
    else:
        myResult.mCompactionRiskLevel = "Low"

    myResult.mSoilPhysicalYieldMult = max(
        0.85,
        min(1.12, 1.0 + 0.07 * myWeedScore + 0.04 * myPigOffset - 0.12 * myCompRisk),
    )

    myResult.mDivertedKgPerHousehold = myResult.mDivertedFuelTemperKg / myHouseholdCount
    if myFallowHa > 0.0:
        myResult.mNetManureNKgPerFallowHa = myResult.mDirectFallowFoldingNKg / myFallowHa
    if myCerealSownHa > 0.0:
        myResult.mNetManureNKgPerCerealHa = myResult.mNetFieldManureNKg / myCerealSownHa

    # Inner manuring halo (~inner 25% of cropland or up to ~65 ha) receives carted corral muck
    myInnerHaloArea = max(10.0, min(65.0, 0.25 * max(myFallowHa + myCerealSownHa, 40.0)))
    myResult.mInnerHaloNKgPerHa = myResult.mInnerHaloCartedNKg / myInnerHaloArea

    # Manure-to-woodland fuel coupling: burned dung offsets household firewood harvest
    myWoodDemand = myHouseholdCount * DEFAULT_HOUSEHOLD_WOOD_FUEL_KG_YR
    myWoodOffset = min(
        myWoodDemand,
        myResult.mDivertedFuelTemperKg * FUEL_SHARE_OF_DIVERTED_DUNG * DUNG_TO_WOOD_MASS_RATIO,
    )
    myFuelMetPct = (100.0 * myWoodOffset / myWoodDemand) if myWoodDemand > 0.0 else 0.0
    myNetWood = max(0.0, myWoodDemand - myWoodOffset)
    myWoodSavedHa = myWoodOffset / DEFAULT_WOODLAND_YIELD_KG_PER_HA_YR
    myWoodReqHa = myNetWood / DEFAULT_WOODLAND_YIELD_KG_PER_HA_YR
    myNPerWoodHa = (myResult.mDivertedDungNKg / myWoodSavedHa) if myWoodSavedHa > 0.0 else 0.0

    myResult.mHouseholdWoodDemandKgYr = myWoodDemand
    myResult.mWoodOffsetByDungKgYr = myWoodOffset
    myResult.mFuelDemandMetByDungPct = myFuelMetPct
    myResult.mNetWoodHarvestKgYr = myNetWood
    myResult.mWoodlandSavedHaYr = myWoodSavedHa
    myResult.mWoodlandRequiredHaYr = myWoodReqHa
    myResult.mNitrogenSacrificedPerWoodHaKg = myNPerWoodHa

    # Build 12-month profile list
    for myMIdx in range(12):
        myB = myMonthBuckets[myMIdx]
        myAvgRes = (myB["resWeight"] / myB["resWeightDenom"]) if myB["resWeightDenom"] > 0.0 else 0.0
        myMonthWeed = max(0.0, min(1.0, (myB["weedUnits"] * 12.0) / max(myFallowDenom * 1.1, 1.0)))
        myMonthComp = max(0.0, min(1.0, ((myB["compactionUnits"] - 0.65 * myB["pigUnits"]) * 12.0) / max(myFallowDenom * 0.45, 1.0)))
        myResult.mMonths.append(
            LaMonthlyManureProfile(
                mMonthIndex=myMIdx,
                mMonthName=_MONTH_NAMES[myMIdx],
                mSeasonTag=str(myB["season"]),
                mLocalResidenceFrac=myAvgRes,
                mRetainedFieldNKg=myB["retainedN"],
                mVolatilizedNKg=myB["volatilizedN"],
                mOffsiteLostNKg=myB["offsiteN"],
                mDivertedFuelKg=myB["divertedKg"],
                mWeedSuppressionIndex=myMonthWeed,
                mWetCompactionRisk=myMonthComp,
            )
        )

    myResult.mSummaryNote = (
        f"Under {myStrategyLabel} with {myDiversionPct:.0f}% collectable dung diverted to fuel/temper "
        f"({myResult.mDivertedKgPerHousehold:,.0f} kg/hh/yr), livestock deliver "
        f"{myResult.mNetFieldManureNKg:,.0f} kg plant-available N/yr "
        f"({myResult.mDirectFallowFoldingNKg:,.0f} kg via fallow grazing/folding = "
        f"{myResult.mNetManureNKgPerFallowHa:.1f} kg N/fallow ha; "
        f"{myResult.mInnerHaloCartedNKg:,.0f} kg via inner-ring carting = "
        f"{myResult.mInnerHaloNKgPerHa:.1f} kg N/ha halo). "
        f"Transhumance exports {myResult.mOffsiteTranshumanceLostNKg:,.0f} kg N off-site and seasonal NH3 "
        f"volatilization claims {myResult.mVolatilizedLostNKg:,.0f} kg N; weed suppression is "
        f"{myResult.mWeedSuppressionScore * 100:.0f}% with {myResult.mCompactionRiskLevel} wet compaction risk. "
        f"Burned dung meets {myResult.mFuelDemandMetByDungPct:.0f}% of household fuel need "
        f"(sparing {myResult.mWoodlandSavedHaYr:.1f} ha/yr woodland at {myResult.mNitrogenSacrificedPerWoodHaKg:.1f} kg N sacrificed/ha spared)."
    )
    return myResult
