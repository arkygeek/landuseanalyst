"""Tests for fallow grazing manuring, intentional confinement, species mechanics,
seasonal volatilization, soil compaction/weed control, and dung fuel/temper diversion.
"""

import os
import pytest

from la.gui.lascenariocontroller import LaScenarioController
from la.lib.lacalculations import doCalcsPlantsFirstDairySeparate
from la.lib.lamodel import LaModel
from la.lib import lareports, lascenarioio
from la.lib.lautils import LaUtils

_SCENARIOS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "thesis_scenarios")
)


@pytest.fixture(autouse=True)
def _cleanRegistries():
    yield
    LaUtils.clearRegistries()


def _loadScenario(theFilename: str) -> LaModel:
    myCtrl = LaScenarioController()
    myCtrl.loadScenario(os.path.join(_SCENARIOS_DIR, theFilename))
    return myCtrl.mModel


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_confinement_strategies_differentiate_manure_n_weed_and_compaction():
    """Intentional night folding beats extensive grazing on fallow N; stall/corral cuts compaction."""
    myBase = _loadScenario("shuna_chalcolithic_s01.xml")
    myBase.mConfinementStrategy = "extensive_grazing"
    myBase.mDungDiversionPct = 50.0
    doCalcsPlantsFirstDairySeparate(myBase)
    myExt = myBase.mManuringResult
    assert myExt is not None

    myFoldModel = _loadScenario("shuna_chalcolithic_s01.xml")
    myFoldModel.mConfinementStrategy = "night_folding"
    myFoldModel.mDungDiversionPct = 50.0
    doCalcsPlantsFirstDairySeparate(myFoldModel)
    myFold = myFoldModel.mManuringResult

    myStallModel = _loadScenario("shuna_chalcolithic_s01.xml")
    myStallModel.mConfinementStrategy = "stall_corral"
    myStallModel.mDungDiversionPct = 50.0
    doCalcsPlantsFirstDairySeparate(myStallModel)
    myStall = myStallModel.mManuringResult

    myPigFoldModel = _loadScenario("shuna_chalcolithic_s01.xml")
    myPigFoldModel.mConfinementStrategy = "integrated_rooting_folding"
    myPigFoldModel.mDungDiversionPct = 50.0
    doCalcsPlantsFirstDairySeparate(myPigFoldModel)
    myPigFold = myPigFoldModel.mManuringResult

    assert myFold.mDirectFallowFoldingNKg > myExt.mDirectFallowFoldingNKg
    assert myFold.mWeedSuppressionScore > myExt.mWeedSuppressionScore
    assert myStall.mDivertedFuelTemperKg > myFold.mDivertedFuelTemperKg
    assert myStall.mInnerHaloCartedNKg > myFold.mInnerHaloCartedNKg
    assert myStall.mSoilCompactionRisk < myExt.mSoilCompactionRisk
    assert myPigFold.mVolatilizedLostNKg < myExt.mVolatilizedLostNKg
    assert myPigFold.mWeedSuppressionScore >= myFold.mWeedSuppressionScore


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_dung_diversion_fuel_vs_fertility_tradeoff_and_species_roles():
    """Higher dung diversion supplies household fuel/temper at the expense of field N,
    while species differ realistically in collectability, weed suppression, and compaction.
    """
    myZeroDiv = _loadScenario("shuna_leb1_s05.xml")
    myZeroDiv.mConfinementStrategy = "night_folding"
    myZeroDiv.mDungDiversionPct = 0.0
    doCalcsPlantsFirstDairySeparate(myZeroDiv)

    myHighDiv = _loadScenario("shuna_leb1_s05.xml")
    myHighDiv.mConfinementStrategy = "night_folding"
    myHighDiv.mDungDiversionPct = 90.0
    doCalcsPlantsFirstDairySeparate(myHighDiv)

    myZ = myZeroDiv.mManuringResult
    myH = myHighDiv.mManuringResult
    assert myZ.mDivertedFuelTemperKg == pytest.approx(0.0)
    assert myH.mDivertedFuelTemperKg > 0.0 and myH.mDivertedKgPerHousehold > 100.0
    assert myH.mNetFieldManureNKg < myZ.mNetFieldManureNKg
    # Even at 90% fuel diversion, sheep/goat urine & uncollected pellets sustain positive N
    assert myH.mNetFieldManureNKg > 0.0

    myByClass = {s.mSpeciesGroup: s for s in myH.mSpeciesBreakdown}
    assert "cattle" in myByClass
    assert "pig" in myByClass
    assert myByClass["cattle"].mCompactionEffect > 0.0
    assert myByClass["pig"].mCompactionEffect < 0.0
    assert myH.mPigTillageOffset > 0.0


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_seasonal_volatilization_transhumance_and_soil_balance_integration():
    """Dry summer stubble loses more N to NH3 than autumn ploughing; transhumance exports N off-site."""
    myChalc = _loadScenario("shuna_chalcolithic_s01.xml")
    myChalc.mConfinementStrategy = "night_folding"
    doCalcsPlantsFirstDairySeparate(myChalc)
    myChalcRes = myChalc.mManuringResult

    myLeb1 = _loadScenario("shuna_leb1_s05.xml")
    myLeb1.mConfinementStrategy = "night_folding"
    doCalcsPlantsFirstDairySeparate(myLeb1)
    myLebRes = myLeb1.mManuringResult

    myOct = myChalcRes.mMonths[9]   # Oct pre-plough folding
    myJul = myChalcRes.mMonths[6]   # Jul hot dry stubble
    assert (myOct.mRetainedFieldNKg / max(myOct.mRetainedFieldNKg + myOct.mVolatilizedNKg, 1e-6)) > (
        myJul.mRetainedFieldNKg / max(myJul.mRetainedFieldNKg + myJul.mVolatilizedNKg, 1e-6)
    )
    assert myLebRes.mOffsiteTranshumanceLostNKg > myChalcRes.mOffsiteTranshumanceLostNKg

    assert myChalc.mSoilFertility is not None
    assert myChalc.mSoilFertility.mEstimatedManureNitrogenKg == pytest.approx(myChalcRes.mNetFieldManureNKg)
    assert myChalc.mSoilFertility.mNitrogenBalanceWithManureKg == pytest.approx(
        myChalc.mSoilFertility.mNitrogenBalanceKg + myChalcRes.mNetFieldManureNKg
    )


@pytest.mark.usefixtures("qtApp", "sampleProfilesDir")
def test_manuring_settings_roundtrip_reports_and_golden_parity():
    """New manuring settings round-trip XML/JSON and leave crop/animal area targets unchanged."""
    myBase = _loadScenario("shuna_chalcolithic_s01.xml")
    myBaseLabels = doCalcsPlantsFirstDairySeparate(myBase)

    myCustom = _loadScenario("shuna_chalcolithic_s01.xml")
    myCustom.mConfinementStrategy = "stall_corral"
    myCustom.mDungDiversionPct = 75.0
    myCustom.mDistanceGradedParcels = True
    myCustomLabels = doCalcsPlantsFirstDairySeparate(myCustom)

    assert dict(myCustom.mAreaTargetsCropsMap) == pytest.approx(dict(myBase.mAreaTargetsCropsMap), rel=1e-9)
    assert dict(myCustom.mAreaTargetsAnimalsMap) == pytest.approx(dict(myBase.mAreaTargetsAnimalsMap), rel=1e-9)
    assert float(myCustomLabels.totalLandNeeded) == pytest.approx(float(myBaseLabels.totalLandNeeded), rel=1e-9)

    # XML round-trip
    myXml = myCustom.toXml()
    myReloaded = LaModel()
    assert myReloaded.fromXml(myXml)
    assert myReloaded.mConfinementStrategy == "stall_corral"
    assert myReloaded.mDungDiversionPct == pytest.approx(75.0)
    assert myReloaded.mDistanceGradedParcels is True

    # JSON round-trip
    myDoc = lascenarioio.toDict(myCustom, myCustom.mCropsMap, myCustom.mAnimalsMap)
    myJsonModel, _, _, _ = lascenarioio.fromDict(myDoc)
    assert myJsonModel.mConfinementStrategy == "stall_corral"
    assert myJsonModel.mDungDiversionPct == pytest.approx(75.0)
    assert myJsonModel.mDistanceGradedParcels is True

    # HTML report + JSON export
    myHtml = lareports.toHtmlAgronomyAndWool(myCustom)
    assert "Fallow Grazing Manuring" in myHtml
    assert "Confinement" in myHtml
    myRepDict = lareports.toDict(myCustom)
    assert myRepDict["fallowManuring"]["confinementStrategy"] == "stall_corral"
    assert myRepDict["settings"]["dungDiversionPct"] == pytest.approx(75.0)
