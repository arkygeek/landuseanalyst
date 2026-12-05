"""Unit tests for Phase 3 QGIS engine extensions:
- 3A: Manure-to-woodland fuel trade-off coupling in ``lamanuring``
- 3B: Paleoclimate & drought shocks in ``lasimulation``
- 3C: Regional multi-site pasture competition in ``laregional_agentic``
"""

from __future__ import annotations

from types import SimpleNamespace
import numpy as np

from la.lib.laregional_agentic import (
    LaSiteCatchmentNode,
    analyzeRegionalPastureCompetition,
)
from la.lib.lasimulation import (
    _parcelYieldMultiplier,
    runAgenticSimulation,
)
from la.lib.lamanuring import analyzeFallowManuring


def _mockManuringModel(theDungDiversionPct: float):
    return SimpleNamespace(
        mConfinementStrategy="night_folding",
        mDungDiversionPct=theDungDiversionPct,
        mAreaTargetsCropsFallowMap={"emmer": 90.0},
        mAreaTargetsCropsSownMap={"emmer": 90.0},
        mPopulation=132,
        mHouseholdSize=6.0,
        mFallowMCalPool=15000.0,
        mFallowMCalAllocated=10000.0,
        mSoilFertility=SimpleNamespace(mTotalFallowHa=90.0, mCerealSownHa=90.0),
        mAgenticLandscape=SimpleNamespace(
            mSpeciesSummaries=[
                SimpleNamespace(mAnimalName="Sheep", mSpeciesClass="sheep", mAdults=60.0, mTotalHead=85.0),
                SimpleNamespace(mAnimalName="Cattle", mSpeciesClass="cattle", mAdults=14.0, mTotalHead=20.0),
            ],
            mMonths=[SimpleNamespace(mRecommendedStrategy="Guarded Local Fallow") for _ in range(12)],
        ),
    )


def test_qgis_manuring_woodland_fuel_tradeoff():
    """Diverting more dung to fuel reduces woodland clearance and quantifies N cost."""
    myLow = analyzeFallowManuring(_mockManuringModel(15.0))
    myHigh = analyzeFallowManuring(_mockManuringModel(85.0))

    assert myHigh.mWoodlandSavedHaYr > myLow.mWoodlandSavedHaYr
    assert myHigh.mFuelDemandMetByDungPct > myLow.mFuelDemandMetByDungPct
    assert myHigh.mWoodOffsetByDungKgYr > myLow.mWoodOffsetByDungKgYr
    assert myHigh.mNetWoodHarvestKgYr < myLow.mNetWoodHarvestKgYr
    assert myHigh.mNitrogenSacrificedPerWoodHaKg > 0.0


def test_qgis_simulation_paleoclimate_drought_shocks():
    """4.2 ka BP drought pulse triggers drought years and lowers minimum rainfed yields."""
    myR = np.arange(80, dtype=np.float64)[:, None]
    myC = np.arange(80, dtype=np.float64)[None, :]
    myDem = 20.0 + 0.20 * myC + 0.12 * np.abs(myR - 40.0)
    myGt = (1000.0, 25.0, 0.0, 4000.0, 0.0, -25.0)
    myDist = np.hypot(myC - 36.0, myR - 40.0)
    myArable = myDist <= 30.0
    myGrazing = (~myArable) & (myDist <= 39.0)
    mySettlement = (1000.0 + 36.0 * 25.0, 4000.0 - 40.0 * 25.0)

    myStable = runAgenticSimulation(
        theDem=myDem,
        theGeoTransform=myGt,
        theArableMask=myArable,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazing,
        theYears=55,
        theInitialPopulation=90,
        theAnnualGrowthRate=0.015,
        theSeed=19,
        theClimateRegime="stable",
    )
    myDrought = runAgenticSimulation(
        theDem=myDem,
        theGeoTransform=myGt,
        theArableMask=myArable,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazing,
        theYears=55,
        theInitialPopulation=90,
        theAnnualGrowthRate=0.015,
        theSeed=19,
        theClimateRegime="drought_4_2ka",
    )

    assert myStable.mClimateRegime == "stable"
    assert myStable.mDroughtYearCount == 0
    assert all(y.mRainfallIndex == 1.0 and not y.mIsDroughtYear for y in myStable.mTrajectory)

    assert myDrought.mClimateRegime == "drought_4_2ka"
    assert myDrought.mDroughtYearCount > 0
    assert myDrought.mMinYieldMultiplier < myStable.mMinYieldMultiplier
    assert max(y.mTranshumanceMonths for y in myDrought.mTrajectory) >= max(
        y.mTranshumanceMonths for y in myStable.mTrajectory
    )

    myIrrRetention = _parcelYieldMultiplier(60.0, True, 1.0, 0.5) / _parcelYieldMultiplier(60.0, True, 1.0, 1.0)
    myRainRetention = _parcelYieldMultiplier(60.0, False, 1.0, 0.5) / _parcelYieldMultiplier(60.0, False, 1.0, 1.0)
    assert myIrrRetention > myRainRetention


def test_qgis_regional_pasture_competition():
    """Verify QGIS regional engine deduplication, overlap ha, and transhumance pressure."""
    myFocal = LaSiteCatchmentNode(
        mSiteId=1, mName="Tell esh-Shuna", mX=0.0, mY=0.0,
        mPopulation=220.0, mArableRadiusKm=0.95, mPastureRadiusKm=4.0, mIsFocal=True,
    )
    myCands = [
        LaSiteCatchmentNode(mSiteId=2, mName="Duplicate Shuna", mX=60.0, mY=20.0, mPopulation=170.0, mPastureRadiusKm=3.6),
        LaSiteCatchmentNode(mSiteId=3, mName="Adjacent Tell", mX=3200.0, mY=0.0, mPopulation=165.0, mPastureRadiusKm=3.3),
        LaSiteCatchmentNode(mSiteId=4, mName="Remote Tell", mX=25000.0, mY=0.0, mPopulation=160.0, mPastureRadiusKm=3.0),
    ]
    myRes = analyzeRegionalPastureCompetition(
        theFocalSite=myFocal,
        theCandidateSites=myCands,
        theSearchRadiusKm=15.0,
        theBaseTranshumanceMonths=5,
    )

    assert myRes.mNeighborCount == 1
    assert myRes.mCompetingNeighbors[0].mOtherSiteName == "Adjacent Tell"
    assert myRes.mCompetingNeighbors[0].mOverlapAreaHa > 0.0
    assert myRes.mUniqueOverlapAreaHa > 0.0
    assert myRes.mRecommendedTranshumanceMonths >= myRes.mBaseTranshumanceMonths
    assert 0.0 < myRes.mRecommendedFallowManureScale <= 1.0
