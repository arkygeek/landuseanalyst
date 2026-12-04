"""Pure-Python spatial tests for Stage 2 patchwork parcel tessellation (no Qt)."""

import math
import numpy as np
import pytest
from osgeo import gdal

from la.lib.laparcels import STATE_FALLOW, STATE_PERENNIAL, STATE_SOWN, tessellatePatchworkParcels


def _syntheticValley(theRows: int = 80, theCols: int = 80, theCellM: float = 20.0):
    """Sloped valley-to-hillside DEM (elevation rises east + gently north) with central arable patch."""
    myR = np.arange(theRows, dtype=np.float64)[:, None]
    myC = np.arange(theCols, dtype=np.float64)[None, :]
    myDem = 50.0 + 0.08 * (myC * theCellM) + 0.002 * ((myC - 10.0) ** 2) + 0.02 * (myR * theCellM)
    myGt = (1000.0, float(theCellM), 0.0, 2000.0 + theRows * float(theCellM), 0.0, -float(theCellM))
    mySettlementXY = (1000.0 + (theCols * 0.35) * theCellM, 2000.0 + (theRows * 0.50) * theCellM)
    myDist = np.hypot(myC - theCols * 0.45, myR - theRows * 0.50)
    myCropMask = myDist <= 28.0
    myGrazingMask = (~myCropMask) & (myDist <= 38.0)
    return myDem, myGt, myCropMask, myGrazingMask, mySettlementXY


def test_area_conservation_and_determinism():
    """Total parcel area equals crop mask area and identical seeds give identical outputs."""
    myDem, myGt, myCropMask, myGrazingMask, mySettlement = _syntheticValley()
    myCellAreaHa = abs(myGt[1] * myGt[5]) / 10000.0
    myExpectedHa = float(np.sum(myCropMask)) * myCellAreaHa

    myRes1 = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theTargetParcelHa=0.75,
        theHouseholdCount=16,
        theRegime="scattered",
        theSeed=123,
    )
    myRes2 = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theTargetParcelHa=0.75,
        theHouseholdCount=16,
        theRegime="scattered",
        theSeed=123,
    )

    assert myRes1.mTotalCropHa == pytest.approx(myExpectedHa, rel=1e-6)
    assert sum(p.mAreaHa for p in myRes1.mParcels) == pytest.approx(myExpectedHa, rel=1e-6)
    assert (myRes1.mSownHa + myRes1.mFallowHa + myRes1.mPerennialHa) == pytest.approx(myExpectedHa, rel=1e-6)
    assert np.array_equal(myRes1.mLabelGrid, myRes2.mLabelGrid)
    assert np.array_equal(myRes1.mStateGrid, myRes2.mStateGrid)
    assert len(myRes1.mPolygonsByParcelId) == len(myRes1.mParcels)


def test_contour_weight_reduces_within_parcel_elevation_variance():
    """Contour-aligned clustering reduces within-parcel elevation variance vs. isotropic Voronoi."""
    myDem, myGt, myCropMask, _, mySettlement = _syntheticValley(theRows=90, theCols=90)
    myIso = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theTargetParcelHa=1.0,
        theContourWeight=0.0,
    )
    myAligned = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theTargetParcelHa=1.0,
        theContourWeight=0.80,
    )

    def _meanWithinStd(theRes) -> float:
        myWeighted = 0.0
        myTot = 0.0
        for p in theRes.mParcels:
            myVals = myDem[theRes.mLabelGrid == p.mParcelId]
            myWeighted += float(np.std(myVals)) * len(myVals)
            myTot += len(myVals)
        return myWeighted / myTot

    assert _meanWithinStd(myAligned) < _meanWithinStd(myIso)


def test_perennials_prefer_steeper_arable_slopes():
    """Fixed perennials (olives/grapes) allocate onto steeper arable slopes than annual fields."""
    myDem, myGt, myCropMask, _, mySettlement = _syntheticValley()
    myRes = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theTargetParcelHa=0.75,
        theCropShares={"Emmer": 46.66, "Barley": 15.89, "Olives": 6.15, "Grapes": 15.38},
        thePerennialMinSlopeDeg=4.5,
    )

    myPerenSlopes = [p.mMeanSlopeDeg for p in myRes.mParcels if p.mState == "perennial"]
    myAnnualSlopes = [p.mMeanSlopeDeg for p in myRes.mParcels if p.mState in ("sown", "fallow")]
    assert len(myPerenSlopes) > 0 and len(myAnnualSlopes) > 0
    assert (sum(myPerenSlopes) / len(myPerenSlopes)) > (sum(myAnnualSlopes) / len(myAnnualSlopes))
    assert set(np.unique(myRes.mStateGrid)) == {0, STATE_SOWN, STATE_FALLOW, STATE_PERENNIAL}


def test_spatial_boundary_conflict_regime_ordering():
    """Exact spatial pixel-edge conflict follows block_fallow < generational < scattered."""
    myDem, myGt, myCropMask, myGrazingMask, mySettlement = _syntheticValley()
    myArgs = dict(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theTargetParcelHa=0.75,
        theHouseholdCount=20,
        theCropShares={"Emmer": 50.0, "Barley": 30.0, "Lentils": 15.0, "Olives": 5.0},
        theFallowFraction=0.50,
    )
    myScattered = tessellatePatchworkParcels(theRegime="scattered", **myArgs)
    myGenerational = tessellatePatchworkParcels(theRegime="generational", **myArgs)
    myBlock = tessellatePatchworkParcels(theRegime="block_fallow", **myArgs)

    assert (
        myBlock.mBoundaryStats.mSownToFallowEdgeKm
        < myGenerational.mBoundaryStats.mSownToFallowEdgeKm
        < myScattered.mBoundaryStats.mSownToFallowEdgeKm
    )
    assert (
        myBlock.mBoundaryStats.mTotalVulnerableEdgeKm
        < myGenerational.mBoundaryStats.mTotalVulnerableEdgeKm
        < myScattered.mBoundaryStats.mTotalVulnerableEdgeKm
    )


def test_generational_tenure_distance_gradient():
    """Under generational tenure (thesis Ch. 5 pp. 317–318), founding plots lie closest to site."""
    myDem, myGt, myCropMask, _, mySettlement = _syntheticValley()
    myRes = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theTargetParcelHa=0.75,
        theHouseholdCount=20,
        theRegime="generational",
    )

    myFounding = [p.mDistanceM for p in myRes.mParcels if p.mTenureTier == "founding"]
    myEstablished = [p.mDistanceM for p in myRes.mParcels if p.mTenureTier == "established"]
    myYoung = [p.mDistanceM for p in myRes.mParcels if p.mTenureTier == "young"]

    assert myFounding and myEstablished and myYoung
    assert (sum(myFounding) / len(myFounding)) < (sum(myEstablished) / len(myEstablished)) < (sum(myYoung) / len(myYoung))


def test_shuna_dem_window_late_eb1_crop_mix(shunaDemPath):
    """Run Stage 2 parcel tessellation on a real Tell esh-Shuna North DEM window with LEB I crops."""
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

    myCellX = abs(myGtWin[1])
    myCellY = abs(myGtWin[5])
    myDzDy, myDzDx = np.gradient(myDemWin, myCellY, myCellX)
    mySlope = np.degrees(np.arctan(np.sqrt(myDzDy ** 2 + myDzDx ** 2)))
    myCropMask = np.isfinite(myDemWin) & (mySlope <= 12.0) & (myDemWin <= -100.0)
    if np.sum(myCropMask) < 50:
        # Fallback if window elevations sit slightly higher
        myCropMask = np.isfinite(myDemWin) & (mySlope <= 12.0)

    myLeb1Shares = {
        "Emmer": 46.66,
        "Barley": 15.89,
        "Einkorn": 11.79,
        "Lentils": 4.13,
        "Olives": 6.15,
        "Grapes": 15.38,
    }
    myScat = tessellatePatchworkParcels(
        theDem=myDemWin,
        theGeoTransform=myGtWin,
        theCropMask=myCropMask,
        theSettlementXY=(mySx, mySy),
        theTargetParcelHa=0.75,
        theHouseholdCount=40,
        theRegime="scattered",
        theCropShares=myLeb1Shares,
    )
    myBlock = tessellatePatchworkParcels(
        theDem=myDemWin,
        theGeoTransform=myGtWin,
        theCropMask=myCropMask,
        theSettlementXY=(mySx, mySy),
        theTargetParcelHa=0.75,
        theHouseholdCount=40,
        theRegime="block_fallow",
        theCropShares=myLeb1Shares,
    )

    assert len(myScat.mParcels) >= 10
    assert myScat.mPerennialHa > 0.0
    assert {p.mCropName for p in myScat.mParcels} & {"Grapes", "Olives"}
    assert len(myScat.mPolygonsByParcelId) == len(myScat.mParcels)
    assert myBlock.mBoundaryStats.mTotalVulnerableEdgeKm < myScat.mBoundaryStats.mTotalVulnerableEdgeKm


def test_distance_graded_parcels_smaller_near_settlement():
    """Distance-graded parcels yield smaller inner garden plots near settlement than outer ard strips."""
    myDem, myGt, myCropMask, _, mySettlement = _syntheticValley(theRows=90, theCols=90)
    myRes = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theTargetParcelHa=0.75,
        theHouseholdCount=25,
        theRegime="scattered",
        theSeed=42,
        theDistanceGradedSize=True,
    )
    myInnerAreas = [p.mAreaHa for p in myRes.mParcels if p.mDistanceM <= 400.0]
    myOuterAreas = [p.mAreaHa for p in myRes.mParcels if p.mDistanceM >= 700.0]
    assert myInnerAreas and myOuterAreas
    assert (sum(myInnerAreas) / len(myInnerAreas)) < (sum(myOuterAreas) / len(myOuterAreas))
