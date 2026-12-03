"""Tests for the 12-Month Seasonal Calendar (Thesis Fig. 5.11),
Legume Nitrogen-Fixation Soil Fertility (§ 5.5), and Wool / Fibre Wether
Production (§ 4.2.4 fn. 4.11).
"""

import os
import pytest

from la.gui.lascenariocontroller import LaScenarioController
from la.lib.laagronomy import (
    classifyCropGroup,
    computeCerealFallowMultiplier,
)
from la.lib.lacalculations import (
    doCalcsAnimalsFirstDairySeparate,
    doCalcsPlantsFirstDairySeparate,
)
from la.lib.lamodel import LaModel
from la.lib import lareports, lascenarioio
from la.lib.lautils import LaUtils

_SCENARIOS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "thesis_scenarios")
)


@pytest.fixture(autouse=True)
def _cleanRegistries():
    """Keep process-wide LaUtils registries isolated from sibling test modules."""
    yield
    LaUtils.clearRegistries()


def _loadScenario(theFilename: str) -> LaModel:
    myCtrl = LaScenarioController()
    myCtrl.loadScenario(os.path.join(_SCENARIOS_DIR, theFilename))
    return myCtrl.mModel


def test_crop_group_classification_and_fallow_multiplier():
    assert classifyCropGroup("Lentils") == "legume"
    assert classifyCropGroup("Peas") == "legume"
    assert classifyCropGroup("Horse Bean") == "legume"
    assert classifyCropGroup("Bitter Vetch") == "legume"
    assert classifyCropGroup("Emmer") == "cereal"
    assert classifyCropGroup("Barley") == "cereal"
    assert classifyCropGroup("Olives") == "perennial"

    # High legumes (>=25%) reduce bare cereal fallow; low legumes (<10%) lengthen fallow
    assert computeCerealFallowMultiplier(50.0) == pytest.approx(0.50, abs=1e-6)
    assert computeCerealFallowMultiplier(25.0) == pytest.approx(0.80, abs=1e-6)
    assert computeCerealFallowMultiplier(10.0) == pytest.approx(1.00, abs=1e-6)
    assert computeCerealFallowMultiplier(0.0) == pytest.approx(1.25, abs=1e-6)


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_seasonal_calendar_energy_conservation_and_fig511_phases():
    """Verify exact 12-month conservation and Thesis Fig. 5.11 phenology on Chalcolithic S05."""
    myModel = _loadScenario("shuna_chalcolithic_s05.xml")
    myLabels = doCalcsPlantsFirstDairySeparate(myModel)

    myCal = myModel.mSeasonalCalendar
    assert myCal is not None
    assert len(myCal.mMonths) == 12

    # Exact annual demand, forage partition, and dairy conservation
    mySumDemand = sum(m.mTotalDemandMCal for m in myCal.mMonths)
    mySumFallow = sum(m.mFallowStubbleSupplyMCal for m in myCal.mMonths)
    mySumFodder = sum(m.mFodderSupplyMCal for m in myCal.mMonths)
    mySumPasture = sum(m.mNaturalPastureNeededMCal for m in myCal.mMonths)
    mySumDairy = sum(m.mDairyAvailableMCal for m in myCal.mMonths)

    assert mySumDemand == pytest.approx(myCal.mAnnualDemandMCal, rel=1e-4)
    assert (mySumFallow + mySumFodder + mySumPasture) == pytest.approx(mySumDemand, rel=1e-3)
    assert mySumDairy == pytest.approx(myLabels.dairyMCalories, rel=1e-4)

    # Thesis Fig. 5.11 key windows
    assert "Harvest" in myCal.mMonths[4].mCropPhases  # May
    assert "Harvest" in myCal.mMonths[5].mCropPhases  # Jun
    assert "Stubble Grazing" in myCal.mMonths[6].mCropPhases  # Jul
    assert "Sowing" in myCal.mMonths[9].mCropPhases  # Oct
    assert "Full Dairy" in myCal.mMonths[5].mHerdPhases  # Jun
    assert myCal.mPeakDairyMonth in ("May", "Jun", "Jul")
    assert myCal.mStubbleLactationOverlapPct > 35.0
    assert myCal.mBottleneckPastureHa >= myCal.mSteadyStatePastureHa

    # Compare S01 (with 90-day fodder) vs S02 (no fodder): fodder relieves seasonal bottleneck
    myFeed = _loadScenario("shuna_chalcolithic_s01.xml")
    doCalcsPlantsFirstDairySeparate(myFeed)
    myNoFeed = _loadScenario("shuna_chalcolithic_s02.xml")
    doCalcsPlantsFirstDairySeparate(myNoFeed)
    assert myFeed.mSeasonalCalendar.mBottleneckPastureHa < myNoFeed.mSeasonalCalendar.mBottleneckPastureHa


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_legume_soil_fertility_eeb1_vs_chalcolithic():
    """Early EB I (~44% pulses) reduces fallow under legume feedback; Chalcolithic flags depletion risk."""
    # Early EB I baseline (feedback OFF) vs feedback ON
    myEeb1Off = _loadScenario("shuna_eeb1_s01.xml")
    doCalcsPlantsFirstDairySeparate(myEeb1Off)
    myEeb1CropOff = sum(myEeb1Off.mAreaTargetsCropsMap.values())

    assert myEeb1Off.mSoilFertility is not None
    assert myEeb1Off.mSoilFertility.mLegumeSharePct > 40.0
    assert myEeb1Off.mSoilFertility.mRiskLevel == "Sustainable"
    assert myEeb1Off.mSoilFertility.mEffectiveCerealFallowFactor == pytest.approx(1.0)

    myEeb1On = _loadScenario("shuna_eeb1_s01.xml")
    myEeb1On.mEnableLegumeFertility = True
    doCalcsPlantsFirstDairySeparate(myEeb1On)
    myEeb1CropOn = sum(myEeb1On.mAreaTargetsCropsMap.values())

    assert myEeb1On.mSoilFertility.mFeedbackEnabled is True
    assert myEeb1On.mSoilFertility.mEffectiveCerealFallowFactor < 0.70
    assert myEeb1CropOn < myEeb1CropOff  # shorter cereal fallow saves cropland

    # Chalcolithic has ~8% pulses -> depletion risk, lengthens cereal fallow when enabled
    myChalcOff = _loadScenario("shuna_chalcolithic_s01.xml")
    doCalcsAnimalsFirstDairySeparate(myChalcOff)
    myChalcCropOff = sum(myChalcOff.mAreaTargetsCropsMap.values())
    assert myChalcOff.mSoilFertility.mLegumeSharePct < 15.0

    myChalcOn = _loadScenario("shuna_chalcolithic_s01.xml")
    myChalcOn.mEnableLegumeFertility = True
    doCalcsAnimalsFirstDairySeparate(myChalcOn)
    myChalcCropOn = sum(myChalcOn.mAreaTargetsCropsMap.values())
    if myChalcOn.mSoilFertility.mEffectiveCerealFallowFactor > 1.0:
        assert myChalcCropOn > myChalcCropOff


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_wool_byproduct_and_dedicated_wether_target():
    """Byproduct wool leaves grazing untouched; setting a high wool target adds wethers + pasture."""
    myBase = _loadScenario("shuna_chalcolithic_s05.xml")
    myBaseLabels = doCalcsPlantsFirstDairySeparate(myBase)
    myBaseGrazeHa = sum(myBase.mAreaTargetsAnimalsMap.values())

    assert myBase.mWoolResult is not None
    assert myBase.mWoolResult.mTotalByproductWoolKg > 0.0
    assert myBase.mWoolResult.mTotalDedicatedWethers == 0.0
    assert myBase.mWoolResult.mTotalExtraGrazingHa == 0.0

    # Set a wool target strictly higher than byproduct wool/person so wethers are required
    myTargetKgPerPerson = myBase.mWoolResult.mByproductWoolKgPerPerson + 2.0
    myWoolModel = _loadScenario("shuna_chalcolithic_s05.xml")
    myWoolModel.mWoolTargetKgPerPerson = myTargetKgPerPerson
    myWoolLabels = doCalcsPlantsFirstDairySeparate(myWoolModel)
    myWoolGrazeHa = sum(myWoolModel.mAreaTargetsAnimalsMap.values())

    assert myWoolModel.mWoolResult.mTotalDedicatedWethers > 0.0
    assert myWoolModel.mWoolResult.mTotalExtraGrazingHa > 0.0
    assert myWoolModel.mWoolResult.mTotalWoolKg == pytest.approx(
        myWoolModel.mPopulation * myTargetKgPerPerson, rel=1e-4
    )
    assert myWoolGrazeHa == pytest.approx(
        myBaseGrazeHa + myWoolModel.mWoolResult.mTotalExtraGrazingHa, rel=1e-4
    )
    assert myWoolLabels.totalLandNeeded == pytest.approx(
        myBaseLabels.totalLandNeeded + myWoolModel.mWoolResult.mTotalExtraGrazingHa, rel=1e-4
    )


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_reports_charts_and_serialization_roundtrip():
    """Verify radial Fig. 5.11 chart, feed balance chart, JSON export, and XML/JSON settings roundtrip."""
    myModel = _loadScenario("shuna_leb1_s05.xml")
    myModel.mEnableLegumeFertility = True
    myModel.mWoolTargetKgPerPerson = 1.5
    doCalcsPlantsFirstDairySeparate(myModel)

    mySeasonalHtml = lareports.toHtmlSeasonalCalendar(myModel, theIncludeCharts=True)
    myAgronomyHtml = lareports.toHtmlAgronomyAndWool(myModel)
    assert "data:image/png;base64," in mySeasonalHtml
    assert "12-Month Seasonal Calendar" in mySeasonalHtml
    assert "Legume Nitrogen Fixation" in myAgronomyHtml
    assert "Wool / Fibre Production" in myAgronomyHtml

    myDict = lareports.toDict(myModel)
    assert myDict["settings"]["enableLegumeFertility"] is True
    assert myDict["settings"]["woolTargetKgPerPerson"] == pytest.approx(1.5)
    assert myDict["soilFertility"] is not None
    assert myDict["wool"] is not None
    assert myDict["seasonalCalendar"] is not None
    assert len(myDict["seasonalCalendar"]["months"]) == 12

    # XML roundtrip
    myXml = myModel.toXml()
    myRebuilt = LaModel()
    assert myRebuilt.fromXml(myXml) is True
    assert myRebuilt.mEnableLegumeFertility is True
    assert myRebuilt.mWoolTargetKgPerPerson == pytest.approx(1.5)

    # JSON scenario interchange roundtrip
    myDoc = lascenarioio.toDict(myModel, myModel.mCropsMap, myModel.mAnimalsMap)
    myJsonModel, _, _, _ = lascenarioio.fromDict(myDoc)
    assert myJsonModel.mEnableLegumeFertility is True
    assert myJsonModel.mWoolTargetKgPerPerson == pytest.approx(1.5)
