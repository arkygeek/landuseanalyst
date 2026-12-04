"""Pure-Python spatial tests for Stage 4 multi-year agentic landscape simulation (no Qt)."""

import numpy as np
import pytest
from osgeo import gdal

from la.lib.lasimulation import runAgenticSimulation


def _syntheticBasin(theRows: int = 100, theCols: int = 100, theCellM: float = 25.0):
    """Alluvial valley with wadi trough and expansive potentially arable domain (~400 ha)."""
    myR = np.arange(theRows, dtype=np.float64)[:, None]
    myC = np.arange(theCols, dtype=np.float64)[None, :]
    myWadi = np.abs(myR - theRows * 0.50)
    myDem = 20.0 + 0.25 * myC + 0.01 * (myC ** 1.4) + 0.15 * myWadi
    myGt = (1000.0, float(theCellM), 0.0, 2000.0 + theRows * float(theCellM), 0.0, -float(theCellM))
    mySettlement = (1000.0 + (theCols * 0.45) * theCellM, 2000.0 + (theRows * 0.50) * theCellM)
    myDist = np.hypot(myC - theCols * 0.45, myR - theRows * 0.50)
    myArable = myDist <= 38.0
    myGrazing = (~myArable) & (myDist <= 48.0)
    return myDem, myGt, myArable, myGrazing, mySettlement


def test_simulation_determinism_and_population_growth():
    """Same seed produces identical trajectory/grids and growing population expands cultivation."""
    myDem, myGt, myArable, myGrazing, mySettlement = _syntheticBasin()
    myArgs = dict(
        theDem=myDem,
        theGeoTransform=myGt,
        theArableMask=myArable,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazing,
        theYears=40,
        theInitialPopulation=80,
        theAnnualGrowthRate=0.03,
        theSeed=77,
    )
    myR1 = runAgenticSimulation(**myArgs)
    myR2 = runAgenticSimulation(**myArgs)

    assert len(myR1.mTrajectory) == 40
    assert myR1.mTrajectory[-1].mPopulation > myR1.mTrajectory[0].mPopulation
    assert myR1.mTrajectory[-1].mHouseholdCount > myR1.mTrajectory[0].mHouseholdCount
    assert myR1.mTrajectory[-1].mCultivatedHa > myR1.mTrajectory[0].mCultivatedHa
    assert [y.toDict() for y in myR1.mTrajectory] == [y.toDict() for y in myR2.mTrajectory]
    assert np.array_equal(myR1.mFinalStateGrid, myR2.mFinalStateGrid)


def test_generational_inheritance_creates_proximity_prestige_gradient():
    """Founding lineages keep inner desirable plots & higher prestige than daughter households (pp. 317–318)."""
    myDem, myGt, myArable, myGrazing, mySettlement = _syntheticBasin()
    myRes = runAgenticSimulation(
        theDem=myDem,
        theGeoTransform=myGt,
        theArableMask=myArable,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazing,
        theYears=60,
        theInitialPopulation=90,
        theAnnualGrowthRate=0.03,
        theRegime="generational",
    )

    myFounders = [h for h in myRes.mHouseholds if h.mGeneration == 0 and h.mParcelIds]
    myDaughters = [h for h in myRes.mHouseholds if h.mGeneration > 0 and h.mParcelIds]
    assert myFounders and myDaughters

    myMeanDistFounders = sum(h.mMeanParcelDistM for h in myFounders) / len(myFounders)
    myMeanDistDaughters = sum(h.mMeanParcelDistM for h in myDaughters) / len(myDaughters)
    assert myMeanDistFounders < myMeanDistDaughters

    myMeanPrestFounders = sum(h.mPrestigeScore for h in myFounders) / len(myFounders)
    myMeanPrestDaughters = sum(h.mPrestigeScore for h in myDaughters) / len(myDaughters)
    assert myMeanPrestFounders > myMeanPrestDaughters
    assert myRes.mTrajectory[-1].mPrestigeGini > 0.05


def test_legume_rich_rotation_sustains_higher_soil_nitrogen_and_yield():
    """Legume-rich rotation (35% pulses) maintains higher soil N and yield multiplier than 2% monoculture."""
    myDem, myGt, myArable, myGrazing, mySettlement = _syntheticBasin()
    myCommon = dict(
        theDem=myDem,
        theGeoTransform=myGt,
        theArableMask=myArable,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazing,
        theYears=45,
        theInitialPopulation=120,
        theAnnualGrowthRate=0.02,
        theFallowFraction=0.30,
        theSeed=42,
    )
    myHighPulse = runAgenticSimulation(theLegumeShare=0.35, **myCommon)
    myLowPulse = runAgenticSimulation(theLegumeShare=0.02, **myCommon)

    assert myHighPulse.mTrajectory[-1].mMeanSoilNKgHa > myLowPulse.mTrajectory[-1].mMeanSoilNKgHa
    assert myHighPulse.mTrajectory[-1].mMeanYieldMultiplier > myLowPulse.mTrajectory[-1].mMeanYieldMultiplier


def test_satellite_hamlet_budding_and_cropland_engulfment():
    """As cropland expands past the threshold radius, early pastoral hamlets get engulfed (pp. 354–355)."""
    myDem, myGt, myArable, myGrazing, mySettlement = _syntheticBasin()
    myRes = runAgenticSimulation(
        theDem=myDem,
        theGeoTransform=myGt,
        theArableMask=myArable,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazing,
        theYears=70,
        theInitialPopulation=80,
        theAnnualGrowthRate=0.035,
        theSatelliteRadiusThresholdKm=0.55,
        theRegime="generational",
    )

    assert len(myRes.mSatelliteHamlets) >= 2
    assert any(h.mIsActive for h in myRes.mSatelliteHamlets)
    assert any((not h.mIsActive) and h.mReason == "engulfed_by_cropland" for h in myRes.mSatelliteHamlets)


def test_block_fallow_maintains_lower_conflict_edge_across_decades():
    """Two-sector block fallowing keeps unfenced crop-edge conflict lower than scattered strips over 50 yrs."""
    myDem, myGt, myArable, myGrazing, mySettlement = _syntheticBasin()
    myCommon = dict(
        theDem=myDem,
        theGeoTransform=myGt,
        theArableMask=myArable,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazing,
        theYears=50,
        theInitialPopulation=120,
        theAnnualGrowthRate=0.02,
        theSeed=19,
    )
    myScat = runAgenticSimulation(theRegime="scattered", **myCommon)
    myBlk = runAgenticSimulation(theRegime="block_fallow", **myCommon)

    assert myBlk.mTrajectory[-1].mVulnerableEdgeKm < myScat.mTrajectory[-1].mVulnerableEdgeKm
    assert (sum(y.mVulnerableEdgeKm for y in myBlk.mTrajectory)
            < sum(y.mVulnerableEdgeKm for y in myScat.mTrajectory))


def test_shuna_dem_multi_generation_simulation(shunaDemPath):
    """Run a 60-year simulation on the real Tell esh-Shuna North DEM window."""
    myDs = gdal.Open(shunaDemPath)
    myGtFull = myDs.GetGeoTransform()
    mySx, mySy = 744800.0, 3611100.0
    myCol0 = int((mySx - myGtFull[0]) / myGtFull[1]) - 75
    myRow0 = int((mySy - myGtFull[3]) / myGtFull[5]) - 75
    myDemWin = myDs.GetRasterBand(1).ReadAsArray(myCol0, myRow0, 150, 150).astype(np.float64)
    myGtWin = (
        myGtFull[0] + myCol0 * myGtFull[1],
        myGtFull[1],
        0.0,
        myGtFull[3] + myRow0 * myGtFull[5],
        0.0,
        myGtFull[5],
    )
    myDs = None

    myDzDy, myDzDx = np.gradient(myDemWin, abs(myGtWin[5]), abs(myGtWin[1]))
    mySlope = np.degrees(np.arctan(np.sqrt(myDzDy ** 2 + myDzDx ** 2)))
    myArable = np.isfinite(myDemWin) & (mySlope <= 9.0) & (myDemWin <= -100.0)
    myGrazing = np.isfinite(myDemWin) & (~myArable) & (mySlope <= 15.0)

    myRes = runAgenticSimulation(
        theDem=myDemWin,
        theGeoTransform=myGtWin,
        theArableMask=myArable,
        theSettlementXY=(mySx, mySy),
        theGrazingMask=myGrazing,
        theYears=60,
        theInitialPopulation=150,
        theAnnualGrowthRate=0.025,
        theRegime="generational",
        theLegumeShare=0.20,
        thePerennialShare=0.15,
        theSatelliteRadiusThresholdKm=0.85,
    )

    assert len(myRes.mTrajectory) == 60
    assert myRes.mTrajectory[-1].mCultivatedHa > myRes.mTrajectory[0].mCultivatedHa
    assert len(myRes.mSatelliteHamlets) >= 1
    assert any(p.mIsIrrigated for p in myRes.mFinalParcels)
    assert len(myRes.mPolygonsByParcelId) >= len(myRes.mFinalParcels)


def test_inner_manuring_halo_and_dung_diversion_soil_n():
    """Lower dung diversion & inner-halo carting elevate inner-ring soil N over unmanured outer fields."""
    myDem, myGt, myArable, myGrazing, mySettlement = _syntheticBasin()
    myCommon = dict(
        theDem=myDem,
        theGeoTransform=myGt,
        theArableMask=myArable,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazing,
        theYears=35,
        theInitialPopulation=120,
        theAnnualGrowthRate=0.02,
        theConfinementStrategy="stall_corral",
        theSeed=42,
    )
    myManured = runAgenticSimulation(
        theDungDiversionPct=10.0,
        theInnerHaloNKgPerHa=18.0,
        **myCommon,
    )
    myDiverted = runAgenticSimulation(
        theDungDiversionPct=95.0,
        theInnerHaloNKgPerHa=0.0,
        **myCommon,
    )
    assert myManured.mTrajectory[-1].mMeanSoilNKgHa > myDiverted.mTrajectory[-1].mMeanSoilNKgHa
    myInner = [p.mSoilNKgHa for p in myManured.mFinalParcels if p.mState != "unclaimed" and p.mDistanceM <= 450.0]
    myOuter = [p.mSoilNKgHa for p in myManured.mFinalParcels if p.mState != "unclaimed" and p.mDistanceM >= 800.0]
    assert myInner and myOuter
    assert (sum(myInner) / len(myInner)) > (sum(myOuter) / len(myOuter))
