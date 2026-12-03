"""Tests for Stage 1 Agentic Intra-Catchment Landscape Engine
('Life Without Barbed Wire': household/shepherd labor, unfenced crop
vulnerability, and seasonal transhumance pressure).
"""

import os
import pytest

from la.gui.lascenariocontroller import LaScenarioController
from la.lib.lacalculations import (
    doCalcsAnimalsFirstDairySeparate,
    doCalcsAnimalsFirstIncludeDairy,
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


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_household_and_shepherd_scaling():
    """Household count, parcel counts, and thesis §7.2 cattle-per-shepherd ratio (15/shepherd)."""
    myChalc = _loadScenario("shuna_chalcolithic_s01.xml")
    doCalcsPlantsFirstDairySeparate(myChalc)
    myRes = myChalc.mAgenticLandscape
    assert myRes is not None
    assert myRes.mHouseholds == pytest.approx(100.0 / 6.0, rel=1e-4)
    assert myRes.mTotalParcelCount > 0
    assert myRes.mAnnualParcelCount > 0
    assert myRes.mArableRingRadiusKm > 0.0

    myLeb1 = _loadScenario("shuna_leb1_s05.xml")
    myLeb1.mHouseholdSize = 8.0
    doCalcsPlantsFirstDairySeparate(myLeb1)
    myLebRes = myLeb1.mAgenticLandscape
    assert myLebRes is not None
    assert myLebRes.mHouseholds == pytest.approx(2000.0 / 8.0, rel=1e-4)

    myCattle = next((s for s in myLebRes.mSpeciesSummaries if s.mSpeciesClass == "cattle"), None)
    assert myCattle is not None
    assert myCattle.mAdults > 0.0
    assert myCattle.mShepherdCapacity == pytest.approx(15.0)
    assert myCattle.mBaseHerdersRequired == pytest.approx(myCattle.mAdults / 15.0, rel=1e-4)
    assert myCattle.mHeadPerHousehold == pytest.approx(myCattle.mTotalHead / myLebRes.mHouseholds, rel=1e-4)


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_no_barbed_wire_regime_ordering():
    """Block-fallow < generational < scattered for exposed crop–herd perimeter & vigilance labor."""
    myModel = _loadScenario("shuna_leb1_s05.xml")
    doCalcsPlantsFirstDairySeparate(myModel)
    myRes = myModel.mAgenticLandscape
    assert myRes is not None

    myByKey = {r.mRegimeKey: r for r in myRes.mRegimeComparison}
    assert set(myByKey.keys()) == {"scattered", "generational", "block_fallow"}

    myBlock = myByKey["block_fallow"]
    myGen = myByKey["generational"]
    myScat = myByKey["scattered"]

    assert myBlock.mAnnualConflictPerimeterKm < myGen.mAnnualConflictPerimeterKm < myScat.mAnnualConflictPerimeterKm
    assert myBlock.mTotalConflictPerimeterKm < myGen.mTotalConflictPerimeterKm < myScat.mTotalConflictPerimeterKm
    assert myBlock.mPeakVigilanceHerders < myGen.mPeakVigilanceHerders < myScat.mPeakVigilanceHerders
    assert myRes.mBlockFallowPerimeterSavingsPct > 40.0

    # Switching active regime updates active perimeter and vigilance demand without altering crop/grazing area
    myCropBefore = sum(myModel.mAreaTargetsCropsMap.values())
    myModel.mFieldLayoutRegime = "block_fallow"
    doCalcsPlantsFirstDairySeparate(myModel)
    assert sum(myModel.mAreaTargetsCropsMap.values()) == pytest.approx(myCropBefore, abs=1e-6)
    assert myModel.mAgenticLandscape.mActiveConflictPerimeterKm == pytest.approx(myBlock.mTotalConflictPerimeterKm, rel=1e-4)


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_crop_vulnerability_phenology_and_perennial_growth():
    """Annual vulnerability peaks Mar–Apr (1.0) and opens to stubble Jul–Sep (0.0); perennials surge in LEB I."""
    myChalc = _loadScenario("shuna_chalcolithic_s05.xml")
    doCalcsPlantsFirstDairySeparate(myChalc)
    myChalcRes = myChalc.mAgenticLandscape

    myLeb1 = _loadScenario("shuna_leb1_s05.xml")
    doCalcsPlantsFirstDairySeparate(myLeb1)
    myLebRes = myLeb1.mAgenticLandscape

    assert len(myLebRes.mMonths) == 12
    # Mar (idx 2) and Apr (idx 3) peak at 1.00; Jul–Sep (idx 6, 7, 8) drop to 0.00 stubble access
    assert myLebRes.mMonths[2].mAnnualVulnerability == pytest.approx(1.0)
    assert myLebRes.mMonths[3].mAnnualVulnerability == pytest.approx(1.0)
    for mySummerIdx in (6, 7, 8):
        assert myLebRes.mMonths[mySummerIdx].mAnnualVulnerability == pytest.approx(0.0)
        assert myLebRes.mMonths[mySummerIdx].mTranshumancePressure < myLebRes.mMonths[2].mTranshumancePressure
        assert myLebRes.mMonths[mySummerIdx].mRecommendedStrategy == "Valley Floor / Stubble"

    # Perennial enclosure perimeter expands sharply from Chalcolithic (olives 1.53%) to LEB I (olives 6.15% + grapes 15.38%)
    assert myLebRes.mPerennialCroplandHa > myChalcRes.mPerennialCroplandHa * 10.0
    assert myLebRes.mPerennialEnclosurePerimeterKm > myChalcRes.mPerennialEnclosurePerimeterKm * 10.0


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_demographic_scaling_across_shuna_periods():
    """Arable radius, conflict perimeter, and transhumance pressure rise Chalcolithic -> EEB I -> LEB I."""
    myChalc = _loadScenario("shuna_chalcolithic_s05.xml")
    doCalcsPlantsFirstDairySeparate(myChalc)

    myEeb1 = _loadScenario("shuna_eeb1_s05.xml")
    doCalcsPlantsFirstDairySeparate(myEeb1)

    myLeb1High = _loadScenario("shuna_leb1_s11.xml")
    doCalcsPlantsFirstDairySeparate(myLeb1High)

    myR1 = myChalc.mAgenticLandscape
    myR2 = myEeb1.mAgenticLandscape
    myR3 = myLeb1High.mAgenticLandscape

    assert myR1.mArableRingRadiusKm < myR2.mArableRingRadiusKm < myR3.mArableRingRadiusKm
    assert myR1.mActiveConflictPerimeterKm < myR2.mActiveConflictPerimeterKm < myR3.mActiveConflictPerimeterKm
    assert myR1.mPeakConflictScore < myR2.mPeakConflictScore < myR3.mPeakConflictScore
    assert myR1.mTranshumanceMonthCount < myR3.mTranshumanceMonthCount
    assert myR1.mTranshumanceRegimeLabel == "Local Sedentary"
    assert myR3.mTranshumanceRegimeLabel == "Extended Transhumance / Satellite Hamlets"


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_golden_parity_roundtrip_reports_and_afid_fallback():
    """Golden S01 parity holds, XML/JSON round-trip preserves settings, HTML/dict/AF-ID fallback work."""
    myModel = _loadScenario("shuna_chalcolithic_s01.xml")
    myModel.mHouseholdSize = 7.5
    myModel.mFieldLayoutRegime = "generational"
    myModel.mTargetParcelHa = 1.25
    doCalcsAnimalsFirstDairySeparate(myModel)

    # Golden parity preserved
    assert sum(myModel.mAreaTargetsCropsMap.values()) == pytest.approx(191.91, abs=0.1)
    assert sum(myModel.mAreaTargetsAnimalsMap.values()) == pytest.approx(82.36, abs=0.1)

    # XML round-trip
    myRebuilt = LaModel()
    assert myRebuilt.fromXml(myModel.toXml())
    assert myRebuilt.mHouseholdSize == pytest.approx(7.5)
    assert myRebuilt.mFieldLayoutRegime == "generational"
    assert myRebuilt.mTargetParcelHa == pytest.approx(1.25)

    # JSON round-trip via lascenarioio
    myDoc = lascenarioio.toDict(myModel, dict(myModel.mCropsMap), dict(myModel.mAnimalsMap))
    myRestored, _, _, _ = lascenarioio.fromDict(myDoc)
    assert myRestored.mHouseholdSize == pytest.approx(7.5)
    assert myRestored.mFieldLayoutRegime == "generational"
    assert myRestored.mTargetParcelHa == pytest.approx(1.25)

    # Report HTML & JSON dict export
    myHtml = lareports.toHtmlAgenticLandscape(myModel, theIncludeCharts=True)
    assert "No Barbed Wire" in myHtml
    assert "Generational concentric rings" in myHtml
    assert "data:image/png;base64," in myHtml
    myFull = lareports.buildFullReportHtml(myModel, "Animals First (Dairy Separate)")
    assert "Transhumance Schedule" in myFull
    myReportDict = lareports.toDict(myModel)
    assert myReportDict["settings"]["householdSize"] == pytest.approx(7.5)
    assert myReportDict["settings"]["fieldLayoutRegime"] == "generational"
    assert myReportDict["agenticLandscape"]["peakConflictMonth"] != ""

    # AF-ID fallback when mAnimalHerdMap is empty
    myAfId = _loadScenario("shuna_chalcolithic_s05.xml")
    doCalcsAnimalsFirstIncludeDairy(myAfId)
    assert myAfId.mAgenticLandscape is not None
    assert len(myAfId.mAgenticLandscape.mMonths) == 12
    assert "Animals-First Include-Dairy" in myAfId.mAgenticLandscape.mSummaryNote
