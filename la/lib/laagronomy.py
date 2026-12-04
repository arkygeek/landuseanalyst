"""
laagronomy.py — Agronomic soil-fertility (legume nitrogen fixation) and
secondary-product wool/fibre production modules (no Qt, no GDAL).

Implements two thesis future-work items:

1. **Legume nitrogen-fixation & soil-fertility rotation effects** (Jorgenson
   thesis § 5.5.1–5.5.3, pp. 132–133):
   Quantifies the annual sown share of nitrogen-fixing pulses (lentils, peas,
   horse beans, bitter vetch, grass peas) relative to cereals (emmer, einkorn,
   barley) and estimates a settlement-scale nitrogen balance. When opt-in
   fertility feedback (``mEnableLegumeFertility``) is active, legume-rich
   rotations (such as Early EB I Tell esh-Shuna North at ~44% pulses) reduce
   required bare cereal fallow toward a sustainable floor, whereas low-legume
   cereal monocultures trigger a longer-fallow penalty (Campbell 2009, cited
   in thesis § 5.5.3 p. 133).

2. **Wool / fibre production & wether-flock trade-off** (Jorgenson thesis
   § 4.2.4 fn. 4.11, p. 74; § 4.3.7, p. 95):
   Computes annual raw fleece production (kg/yr) from standing adult herds
   using ``LaAnimal.fleece`` and ``LaAnimal.fleeceWeightKg``. When an opt-in
   per-capita textile target (``mWoolTargetKgPerPerson``) exceeds byproduct
   clip from the meat/dairy breeding flock, calculates the additional
   non-reproducing adult wool wethers, maintenance feed (MCal/yr), and natural
   grazing land (ha) needed to satisfy the settlement's fibre requirement.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from la.lib.lamodel import LaModel

# ---------------------------------------------------------------------------
# Crop functional-group classification (rainfed Southern Levant agronomy)
# ---------------------------------------------------------------------------
_LEGUME_KEYWORDS = (
    "lentil",
    "pea",
    "bean",
    "vetch",
    "chickpea",
    "lupin",
    "pulse",
    "legume",
    "faba",
    "fava",
    "alfalfa",
    "clover",
)

_CEREAL_KEYWORDS = (
    "emmer",
    "einkorn",
    "barley",
    "wheat",
    "millet",
    "oat",
    "rye",
    "spelt",
    "sorghum",
    "cereal",
)

_PERENNIAL_KEYWORDS = (
    "olive",
    "grape",
    "vine",
    "fig",
    "date",
    "almond",
    "pomegranate",
    "orchard",
    "pistachio",
)

# Agronomic nitrogen constants (rainfed semi-arid Mediterranean / Near Eastern
# low-input farming: ~500 kg/ha cereal grain yields, traditional pulse rotations)
DEFAULT_LEGUME_N_FIXATION_KG_PER_HA = 45.0   # net residual N available to rotation
DEFAULT_CEREAL_N_EXPORT_KG_PER_HA = 30.0     # N removed in harvested grain + straw
DEFAULT_FALLOW_N_CREDIT_KG_PER_HA = 15.0     # mineralised N + manure on rested fallow

# Thresholds for opt-in cereal fallow adjustment
LEGUME_SUSTAINABLE_SHARE_PCT = 25.0          # >=25% pulses supports reduced bare fallow
LEGUME_DEPLETION_THRESHOLD_PCT = 10.0        # <10% pulses risks N depletion without longer fallow
MIN_CEREAL_FALLOW_MULTIPLIER = 0.50          # floor at 50% of nominal fallow ratio
MAX_CEREAL_FALLOW_MULTIPLIER = 1.25          # +25% longer fallow under severe N depletion

# Recommended archaeological fleece weight warning threshold (kg raw fleece/head/yr)
PREHISTORIC_FLEECE_SANITY_MAX_KG = 4.0
DEFAULT_TEXTILE_BENCHMARK_KG_PER_PERSON = 1.5


def classifyCropGroup(theCropName: str) -> str:
    """Classify a crop name into ``'legume'``, ``'cereal'``, ``'perennial'``, or ``'other'``."""
    myLower = (theCropName or "").strip().lower()
    if any(k in myLower for k in _LEGUME_KEYWORDS):
        return "legume"
    if any(k in myLower for k in _CEREAL_KEYWORDS):
        return "cereal"
    if any(k in myLower for k in _PERENNIAL_KEYWORDS):
        return "perennial"
    return "other"


def isLegumeCrop(theCrop) -> bool:
    """Return True if ``theCrop`` is a nitrogen-fixing legume."""
    if theCrop is None:
        return False
    myExplicit = getattr(theCrop, "isLegume", None)
    if isinstance(myExplicit, bool):
        return myExplicit
    return classifyCropGroup(getattr(theCrop, "name", "")) == "legume"


def isCerealCrop(theCrop) -> bool:
    """Return True if ``theCrop`` is a nitrogen-depleting annual cereal."""
    if theCrop is None:
        return False
    return classifyCropGroup(getattr(theCrop, "name", "")) == "cereal"


@dataclass
class LaSoilFertilityResult:
    """Settlement-scale legume nitrogen-fixation & rotation sustainability report."""

    mAnnualCropSownHa: float = 0.0
    mLegumeSownHa: float = 0.0
    mCerealSownHa: float = 0.0
    mPerennialSownHa: float = 0.0
    mTotalFallowHa: float = 0.0
    mLegumeSharePct: float = 0.0
    mCerealSharePct: float = 0.0
    mEstimatedNitrogenFixedKg: float = 0.0
    mEstimatedFallowNitrogenCreditKg: float = 0.0
    mEstimatedCerealNitrogenExportKg: float = 0.0
    mNitrogenBalanceKg: float = 0.0
    mNitrogenBalanceKgPerCerealHa: float = 0.0
    mEstimatedManureNitrogenKg: float = 0.0
    mNitrogenBalanceWithManureKg: float = 0.0
    mFeedbackEnabled: bool = False
    mEffectiveCerealFallowFactor: float = 1.0
    mRiskLevel: str = "Sustainable"
    mLegumeCropNames: List[str] = field(default_factory=list)
    mCerealCropNames: List[str] = field(default_factory=list)
    mSummaryNote: str = ""

    def toDict(self) -> Dict:
        return {
            "annualCropSownHa": round(self.mAnnualCropSownHa, 2),
            "legumeSownHa": round(self.mLegumeSownHa, 2),
            "cerealSownHa": round(self.mCerealSownHa, 2),
            "perennialSownHa": round(self.mPerennialSownHa, 2),
            "totalFallowHa": round(self.mTotalFallowHa, 2),
            "legumeSharePct": round(self.mLegumeSharePct, 2),
            "cerealSharePct": round(self.mCerealSharePct, 2),
            "estimatedNitrogenFixedKg": round(self.mEstimatedNitrogenFixedKg, 1),
            "estimatedFallowNitrogenCreditKg": round(self.mEstimatedFallowNitrogenCreditKg, 1),
            "estimatedCerealNitrogenExportKg": round(self.mEstimatedCerealNitrogenExportKg, 1),
            "nitrogenBalanceKg": round(self.mNitrogenBalanceKg, 1),
            "nitrogenBalanceKgPerCerealHa": round(self.mNitrogenBalanceKgPerCerealHa, 2),
            "estimatedManureNitrogenKg": round(self.mEstimatedManureNitrogenKg, 1),
            "nitrogenBalanceWithManureKg": round(self.mNitrogenBalanceWithManureKg, 1),
            "feedbackEnabled": self.mFeedbackEnabled,
            "effectiveCerealFallowFactor": round(self.mEffectiveCerealFallowFactor, 3),
            "riskLevel": self.mRiskLevel,
            "legumeCropNames": list(self.mLegumeCropNames),
            "cerealCropNames": list(self.mCerealCropNames),
            "summaryNote": self.mSummaryNote,
        }


def computeCerealFallowMultiplier(theLegumeSharePct: float) -> float:
    """Compute the cereal fallow-ratio multiplier from annual legume area share (%).

    * ``legumeSharePct >= 25%`` (e.g. Early EB I at ~44% pulses): linearly
      reduces bare cereal fallow down to ``0.50x`` at 50%+ pulses.
    * ``10% <= legumeSharePct < 25%``: interpolates smoothly between ``1.00x``
      (at 10%) and ``0.80x`` (at 25%).
    * ``legumeSharePct < 10%`` (continuous cereal dominance, thesis § 5.5.3):
      increases bare fallow up to ``1.25x`` at 0% legumes to offset soil N
      depletion.
    """
    myShare = max(0.0, min(100.0, float(theLegumeSharePct)))
    if myShare >= LEGUME_SUSTAINABLE_SHARE_PCT:
        # 25% -> 0.80, 50%+ -> 0.50
        myProgress = min(1.0, (myShare - LEGUME_SUSTAINABLE_SHARE_PCT) / 25.0)
        return max(MIN_CEREAL_FALLOW_MULTIPLIER, 0.80 - 0.30 * myProgress)
    if myShare >= LEGUME_DEPLETION_THRESHOLD_PCT:
        # 10% -> 1.00, 25% -> 0.80
        myProgress = (myShare - LEGUME_DEPLETION_THRESHOLD_PCT) / (
            LEGUME_SUSTAINABLE_SHARE_PCT - LEGUME_DEPLETION_THRESHOLD_PCT
        )
        return 1.00 - 0.20 * myProgress
    # 0% -> 1.25, 10% -> 1.00
    myDeficit = (LEGUME_DEPLETION_THRESHOLD_PCT - myShare) / LEGUME_DEPLETION_THRESHOLD_PCT
    return min(MAX_CEREAL_FALLOW_MULTIPLIER, 1.00 + 0.25 * myDeficit)


def estimatePreLoopCerealFallowMultiplier(
    theCropsMap: Dict[str, str],
    theCropGetter,
    theCropParamGetter,
) -> float:
    """Estimate the cereal fallow-ratio multiplier before crop areas are finalised.

    Uses each annual crop's ``percentTameCrop / (cropCalories * cropYield)``
    relative area weight so that the fallow adjustment can be applied cleanly
    inside the main crop loop without circular iteration.
    """
    from la.lib.la import AreaUnits

    myLegumeWeight = 0.0
    myAnnualWeight = 0.0
    for myCropGuid, myCropParamGuid in (theCropsMap or {}).items():
        myCrop = theCropGetter(myCropGuid)
        myParam = theCropParamGetter(myCropParamGuid) if myCropParamGuid else None
        if myCrop is None or myParam is None:
            continue
        myGroup = classifyCropGroup(getattr(myCrop, "name", ""))
        if myGroup == "perennial":
            continue
        myShare = float(getattr(myParam, "percentTameCrop", 0.0) or 0.0)
        myCals = float(getattr(myCrop, "cropCalories", 0.0) or 0.0)
        myYield = float(getattr(myCrop, "cropYield", 0.0) or 0.0)
        if getattr(myCrop, "areaUnits", AreaUnits.Hectare) == AreaUnits.Dunum:
            myYield *= 10.0
        mySpoil = float(getattr(myParam, "spoilage", 0.0) or 0.0) * 0.01
        myReseed = float(getattr(myParam, "reseed", 0.0) or 0.0) * 0.01
        if myShare <= 0.0 or myCals <= 0.0 or myYield <= 0.0:
            continue
        myAreaProxy = (myShare / myCals) * (1.0 + mySpoil + myReseed) / myYield
        myAnnualWeight += myAreaProxy
        if myGroup == "legume":
            myLegumeWeight += myAreaProxy

    if myAnnualWeight <= 0.0:
        return 1.0
    myLegumeSharePct = (myLegumeWeight / myAnnualWeight) * 100.0
    return computeCerealFallowMultiplier(myLegumeSharePct)


def analyzeSoilFertility(
    theModel: "LaModel",
    theCropGetter=None,
    theEffectiveCerealFallowFactor: float = 1.0,
) -> LaSoilFertilityResult:
    """Evaluate legume nitrogen fixation and soil-fertility risk from model crop targets."""
    if theCropGetter is None:
        from la.lib.lautils import LaUtils
        theCropGetter = LaUtils.getCrop

    mySownMap = getattr(theModel, "mAreaTargetsCropsSownMap", None) or {}
    myFallowMap = getattr(theModel, "mAreaTargetsCropsFallowMap", None) or {}
    if not mySownMap:
        # Fallback for modes that only populate mAreaTargetsCropsMap (e.g. legacy AF-ID)
        mySownMap = getattr(theModel, "mAreaTargetsCropsMap", None) or {}

    myRes = LaSoilFertilityResult(
        mFeedbackEnabled=bool(getattr(theModel, "mEnableLegumeFertility", False)),
        mEffectiveCerealFallowFactor=float(theEffectiveCerealFallowFactor),
    )

    for myCropGuid, mySownHa in mySownMap.items():
        myCrop = theCropGetter(myCropGuid)
        myName = myCrop.name if myCrop else str(myCropGuid)
        myGroup = classifyCropGroup(myName)
        myHa = max(0.0, float(mySownHa or 0.0))
        myFallowHa = max(0.0, float(myFallowMap.get(myCropGuid, 0.0) or 0.0))
        myRes.mTotalFallowHa += myFallowHa

        if myGroup == "perennial":
            myRes.mPerennialSownHa += myHa
        else:
            myRes.mAnnualCropSownHa += myHa
            if myGroup == "legume":
                myRes.mLegumeSownHa += myHa
                if myHa > 0.0:
                    myRes.mLegumeCropNames.append(myName)
            elif myGroup == "cereal":
                myRes.mCerealSownHa += myHa
                if myHa > 0.0:
                    myRes.mCerealCropNames.append(myName)

    if myRes.mAnnualCropSownHa > 0.0:
        myRes.mLegumeSharePct = (myRes.mLegumeSownHa / myRes.mAnnualCropSownHa) * 100.0
        myRes.mCerealSharePct = (myRes.mCerealSownHa / myRes.mAnnualCropSownHa) * 100.0

    myRes.mEstimatedNitrogenFixedKg = (
        myRes.mLegumeSownHa * DEFAULT_LEGUME_N_FIXATION_KG_PER_HA
    )
    myRes.mEstimatedFallowNitrogenCreditKg = (
        myRes.mTotalFallowHa * DEFAULT_FALLOW_N_CREDIT_KG_PER_HA
    )
    myRes.mEstimatedCerealNitrogenExportKg = (
        myRes.mCerealSownHa * DEFAULT_CEREAL_N_EXPORT_KG_PER_HA
    )
    myRes.mNitrogenBalanceKg = (
        myRes.mEstimatedNitrogenFixedKg
        + myRes.mEstimatedFallowNitrogenCreditKg
        - myRes.mEstimatedCerealNitrogenExportKg
    )
    if myRes.mCerealSownHa > 0.0:
        myRes.mNitrogenBalanceKgPerCerealHa = myRes.mNitrogenBalanceKg / myRes.mCerealSownHa

    if myRes.mAnnualCropSownHa <= 0.0:
        myRes.mRiskLevel = "No Annual Crops"
        myRes.mSummaryNote = "No annual crops selected."
    elif myRes.mLegumeSharePct >= LEGUME_SUSTAINABLE_SHARE_PCT and myRes.mNitrogenBalanceKg >= 0.0:
        myRes.mRiskLevel = "Sustainable"
        myRes.mSummaryNote = (
            f"Legumes cover {myRes.mLegumeSharePct:.1f}% of annual sown cropland "
            f"(fixing ~{myRes.mEstimatedNitrogenFixedKg:,.0f} kg N/yr), strongly "
            f"replenishing cereal nitrogen export and supporting shorter fallow rotations."
        )
    elif myRes.mLegumeSharePct >= LEGUME_DEPLETION_THRESHOLD_PCT and myRes.mNitrogenBalanceKg >= -5.0 * myRes.mCerealSownHa:
        myRes.mRiskLevel = "Moderate Depletion Risk"
        myRes.mSummaryNote = (
            f"Legumes cover {myRes.mLegumeSharePct:.1f}% of annual sown cropland "
            f"(fixing ~{myRes.mEstimatedNitrogenFixedKg:,.0f} kg N/yr). Soil nitrogen "
            f"relies heavily on bare fallow mineralisation (~{myRes.mEstimatedFallowNitrogenCreditKg:,.0f} kg N/yr)."
        )
    else:
        myRes.mRiskLevel = "High Depletion Risk — Longer Fallow Recommended"
        myRes.mSummaryNote = (
            f"Legumes cover only {myRes.mLegumeSharePct:.1f}% of annual sown cropland "
            f"against {myRes.mCerealSharePct:.1f}% cereals. Without increased pulse rotation "
            f"or longer fallow intervals (thesis § 5.5.3), soil nitrogen will deplete."
        )

    return myRes


# ---------------------------------------------------------------------------
# Wool / Fibre Production & Wether-Flock Trade-Off (Thesis § 4.2.4 fn. 4.11)
# ---------------------------------------------------------------------------
@dataclass
class LaAnimalWoolBreakdown:
    """Wool / fibre output and optional dedicated-wether expansion for one species."""

    mAnimalGuid: str
    mAnimalName: str
    mProducesFleece: bool
    mFleeceWeightKgPerHead: float
    mBreedingAdults: float
    mByproductWoolKg: float
    mDedicatedWethers: float = 0.0
    mWetherWoolKg: float = 0.0
    mTotalWoolKg: float = 0.0
    mExtraFeedMCal: float = 0.0
    mExtraGrazingHa: float = 0.0
    mFleeceWeightWarning: str = ""

    def toDict(self) -> Dict:
        return {
            "animalName": self.mAnimalName,
            "producesFleece": self.mProducesFleece,
            "fleeceWeightKgPerHead": round(self.mFleeceWeightKgPerHead, 2),
            "breedingAdults": round(self.mBreedingAdults, 1),
            "byproductWoolKg": round(self.mByproductWoolKg, 2),
            "dedicatedWethers": round(self.mDedicatedWethers, 1),
            "wetherWoolKg": round(self.mWetherWoolKg, 2),
            "totalWoolKg": round(self.mTotalWoolKg, 2),
            "extraFeedMCal": round(self.mExtraFeedMCal, 2),
            "extraGrazingHa": round(self.mExtraGrazingHa, 2),
            "fleeceWeightWarning": self.mFleeceWeightWarning,
        }


@dataclass
class LaWoolResult:
    """Settlement-wide wool/fibre yield and optional wool-target flock trade-off."""

    mByAnimal: Dict[str, LaAnimalWoolBreakdown] = field(default_factory=dict)
    mTotalByproductWoolKg: float = 0.0
    mTotalWetherWoolKg: float = 0.0
    mTotalWoolKg: float = 0.0
    mPopulation: int = 0
    mByproductWoolKgPerPerson: float = 0.0
    mTotalWoolKgPerPerson: float = 0.0
    mTargetWoolKgPerPerson: float = 0.0
    mTargetWoolTotalKg: float = 0.0
    mWoolShortfallBeforeWethersKg: float = 0.0
    mTotalDedicatedWethers: float = 0.0
    mTotalExtraFeedMCal: float = 0.0
    mTotalExtraGrazingHa: float = 0.0
    mTextileSufficiencyStatus: str = "Byproduct Only"
    mWarnings: List[str] = field(default_factory=list)

    def toDict(self) -> Dict:
        return {
            "totalByproductWoolKg": round(self.mTotalByproductWoolKg, 2),
            "totalWetherWoolKg": round(self.mTotalWetherWoolKg, 2),
            "totalWoolKg": round(self.mTotalWoolKg, 2),
            "population": self.mPopulation,
            "byproductWoolKgPerPerson": round(self.mByproductWoolKgPerPerson, 3),
            "totalWoolKgPerPerson": round(self.mTotalWoolKgPerPerson, 3),
            "targetWoolKgPerPerson": round(self.mTargetWoolKgPerPerson, 2),
            "targetWoolTotalKg": round(self.mTargetWoolTotalKg, 2),
            "woolShortfallBeforeWethersKg": round(self.mWoolShortfallBeforeWethersKg, 2),
            "totalDedicatedWethers": round(self.mTotalDedicatedWethers, 1),
            "totalExtraFeedMCal": round(self.mTotalExtraFeedMCal, 2),
            "totalExtraGrazingHa": round(self.mTotalExtraGrazingHa, 2),
            "textileSufficiencyStatus": self.mTextileSufficiencyStatus,
            "warnings": list(self.mWarnings),
            "byAnimal": {v.mAnimalName: v.toDict() for v in self.mByAnimal.values()},
        }


def analyzeWoolProduction(
    theModel: "LaModel",
    theAnimalGetter=None,
    theAnimalParamGetter=None,
) -> LaWoolResult:
    """Compute wool/fibre yield from standing adult herds and optional wool-target wethers."""
    if theAnimalGetter is None or theAnimalParamGetter is None:
        from la.lib.lautils import LaUtils
        if theAnimalGetter is None:
            theAnimalGetter = LaUtils.getAnimal
        if theAnimalParamGetter is None:
            theAnimalParamGetter = LaUtils.getAnimalParameter

    from la.lib.la import EnergyType

    myPop = max(0, int(getattr(theModel, "mPopulation", 0) or 0))
    myTargetPerPerson = max(0.0, float(getattr(theModel, "mWoolTargetKgPerPerson", 0.0) or 0.0))
    myTargetTotalKg = myPop * myTargetPerPerson
    myHerdMap = getattr(theModel, "mAnimalHerdMap", None) or {}
    myAnimalsMap = getattr(theModel, "mAnimalsMap", None) or {}

    myRes = LaWoolResult(
        mPopulation=myPop,
        mTargetWoolKgPerPerson=myTargetPerPerson,
        mTargetWoolTotalKg=myTargetTotalKg,
    )

    myFleeceSpeciesGuids: List[str] = []

    for myAnimalGuid, myAnimalParamGuid in myAnimalsMap.items():
        myAnimal = theAnimalGetter(myAnimalGuid)
        if myAnimal is None:
            continue
        myName = getattr(myAnimal, "name", str(myAnimalGuid))
        myProducesFleece = bool(getattr(myAnimal, "fleece", False))
        myFleeceWt = max(0.0, float(getattr(myAnimal, "fleeceWeightKg", 0.0) or 0.0))
        myHerd = myHerdMap.get(myAnimalGuid, {}) or {}
        myAdults = max(0.0, float(myHerd.get("adults", 0.0) or 0.0))

        myByproductKg = (myAdults * myFleeceWt) if (myProducesFleece and myFleeceWt > 0.0) else 0.0
        myWarning = ""
        if myProducesFleece and myFleeceWt > PREHISTORIC_FLEECE_SANITY_MAX_KG:
            myWarning = (
                f"{myName} fleeceWeightKg={myFleeceWt:.1f} kg/head/yr exceeds typical "
                f"prehistoric Bronze Age fleece weights (~1.0–2.0 kg/head/yr)."
            )
            myRes.mWarnings.append(myWarning)

        myItem = LaAnimalWoolBreakdown(
            mAnimalGuid=myAnimalGuid,
            mAnimalName=myName,
            mProducesFleece=myProducesFleece,
            mFleeceWeightKgPerHead=myFleeceWt,
            mBreedingAdults=myAdults,
            mByproductWoolKg=myByproductKg,
            mTotalWoolKg=myByproductKg,
            mFleeceWeightWarning=myWarning,
        )
        myRes.mByAnimal[myAnimalGuid] = myItem
        myRes.mTotalByproductWoolKg += myByproductKg

        if myProducesFleece and myFleeceWt > 0.0:
            myFleeceSpeciesGuids.append(myAnimalGuid)

    # If a wool target is active and exceeds byproduct wool, compute dedicated adult wethers
    if myTargetTotalKg > 0.0 and myTargetTotalKg > myRes.mTotalByproductWoolKg:
        myShortfall = myTargetTotalKg - myRes.mTotalByproductWoolKg
        myRes.mWoolShortfallBeforeWethersKg = myShortfall

        if myFleeceSpeciesGuids:
            # Distribute wool shortfall proportionally to each fleece species' current adult share
            myWeightSum = sum(
                max(1e-6, myRes.mByAnimal[g].mBreedingAdults) for g in myFleeceSpeciesGuids
            )
            for myGuid in myFleeceSpeciesGuids:
                myItem = myRes.mByAnimal[myGuid]
                myAnimal = theAnimalGetter(myGuid)
                myParamGuid = myAnimalsMap.get(myGuid, "")
                myParam = theAnimalParamGetter(myParamGuid) if myParamGuid else None
                myShare = max(1e-6, myItem.mBreedingAdults) / myWeightSum
                mySpeciesShortfallKg = myShortfall * myShare
                myWethers = mySpeciesShortfallKg / myItem.mFleeceWeightKgPerHead

                # Adult maintenance energy (1 MCal = 1000 kcal; 1 kg TDN = 4.409 MCal)
                myMaint = float(getattr(myAnimal, "maintenance", 0.0) or 0.0)
                myEnergyType = getattr(myAnimal, "feedEnergyType", EnergyType.KCalories)
                if myEnergyType == EnergyType.TDN:
                    myMaintMCalPerDay = myMaint * 4.409
                else:
                    myMaintMCalPerDay = myMaint * 0.001
                myExtraFeedMCal = myWethers * myMaintMCalPerDay * 365.0

                myGrazingProd = float(getattr(myParam, "valueCommonGrazingLand", 0.0) or 0.0) if myParam else 0.0
                myExtraGrazingHa = (myExtraFeedMCal / myGrazingProd) if myGrazingProd > 0.0 else 0.0

                myItem.mDedicatedWethers = myWethers
                myItem.mWetherWoolKg = mySpeciesShortfallKg
                myItem.mTotalWoolKg = myItem.mByproductWoolKg + mySpeciesShortfallKg
                myItem.mExtraFeedMCal = myExtraFeedMCal
                myItem.mExtraGrazingHa = myExtraGrazingHa

                myRes.mTotalWetherWoolKg += mySpeciesShortfallKg
                myRes.mTotalDedicatedWethers += myWethers
                myRes.mTotalExtraFeedMCal += myExtraFeedMCal
                myRes.mTotalExtraGrazingHa += myExtraGrazingHa
        else:
            myRes.mWarnings.append(
                "Wool target is set, but no selected animal species has fleece=True and fleeceWeightKg > 0."
            )

    myRes.mTotalWoolKg = myRes.mTotalByproductWoolKg + myRes.mTotalWetherWoolKg
    if myPop > 0:
        myRes.mByproductWoolKgPerPerson = myRes.mTotalByproductWoolKg / myPop
        myRes.mTotalWoolKgPerPerson = myRes.mTotalWoolKg / myPop

    if myTargetTotalKg > 0.0:
        if myRes.mTotalDedicatedWethers > 0.0:
            myRes.mTextileSufficiencyStatus = (
                f"Target Met via +{myRes.mTotalDedicatedWethers:,.1f} Dedicated Wethers "
                f"(+{myRes.mTotalExtraGrazingHa:,.2f} ha pasture)"
            )
        elif myRes.mTotalByproductWoolKg >= myTargetTotalKg:
            myRes.mTextileSufficiencyStatus = "Target Met by Breeding-Herd Byproduct Alone"
        else:
            myRes.mTextileSufficiencyStatus = "Unmet (No Fleece-Producing Species Selected)"
    else:
        if myRes.mByproductWoolKgPerPerson >= DEFAULT_TEXTILE_BENCHMARK_KG_PER_PERSON:
            myRes.mTextileSufficiencyStatus = (
                f"Self-Sufficient Byproduct ({myRes.mByproductWoolKgPerPerson:.2f} kg/person/yr)"
            )
        elif myRes.mTotalByproductWoolKg > 0.0:
            myRes.mTextileSufficiencyStatus = (
                f"Below {DEFAULT_TEXTILE_BENCHMARK_KG_PER_PERSON:.1f} kg/person Benchmark "
                f"({myRes.mByproductWoolKgPerPerson:.2f} kg/person/yr)"
            )
        else:
            myRes.mTextileSufficiencyStatus = "No Fleece Produced"

    return myRes
