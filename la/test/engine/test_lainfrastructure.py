"""Pure-Python spatial tests for Stage 3 intra-catchment micro-infrastructure (no Qt)."""

import numpy as np
import pytest
from osgeo import gdal

from la.lib.lainfrastructure import analyzeMicroInfrastructure
from la.lib.laparcels import tessellatePatchworkParcels


def _wadiAlluvialDem(theRows: int = 90, theCols: int = 90, theCellM: float = 20.0):
    """
    Synthetic alluvial fan + incised wadi descending from east foothills to west valley.
    Wadi runs east-west along the center row, giving high D8 flow accumulation above the fan.
    """
    myR = np.arange(theRows, dtype=np.float64)[:, None]
    myC = np.arange(theCols, dtype=np.float64)[None, :]
    # Gentle downward slope westwards (col decreasing) + V-shaped wadi trough along middle row
    myWadiOffset = np.abs(myR - theRows * 0.50)
    myDem = 10.0 + 0.35 * myC + 0.012 * (myC ** 1.5) + 0.18 * myWadiOffset
    myGt = (1000.0, float(theCellM), 0.0, 2000.0 + theRows * float(theCellM), 0.0, -float(theCellM))
    mySettlementXY = (1000.0 + (theCols * 0.35) * theCellM, 2000.0 + (theRows * 0.50) * theCellM)

    myDist = np.hypot(myC - theCols * 0.42, myR - theRows * 0.50)
    myCropMask = (myDist <= 26.0) & (myC >= 12) & (myC <= 75)
    myGrazingMask = (~myCropMask) & (myDist <= 40.0)
    return myDem, myGt, myCropMask, myGrazingMask, mySettlementXY


def test_gravity_canals_are_monotonically_non_increasing():
    """Wadi off-take canals strictly never flow uphill and command downslope parcels."""
    myDem, myGt, myCropMask, myGrazingMask, mySettlement = _wadiAlluvialDem()
    myPatch = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theTargetParcelHa=0.75,
        theHouseholdCount=20,
        theRegime="scattered",
    )
    myInfra = analyzeMicroInfrastructure(
        theDem=myDem,
        theGeoTransform=myGt,
        thePatchwork=myPatch,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theMaxCanals=3,
        theWadiAccumFraction=0.01,
    )

    assert np.any(myInfra.mWadiMask)
    assert len(myInfra.mCanals) >= 1
    for myCanal in myInfra.mCanals:
        assert len(myCanal.mElevationsM) >= 3
        assert all(e1 <= e0 + 1e-9 for e0, e1 in zip(myCanal.mElevationsM, myCanal.mElevationsM[1:]))
        assert myCanal.mLengthM > 0.0
    assert myInfra.mIrrigatedAreaHa > 0.0
    assert len(myInfra.mIrrigatedParcelIds) >= 1


def test_footpaths_avoid_sown_interiors_under_penalty():
    """Penalizing sown interiors pushes farmer footpaths onto parcel headlands."""
    myDem, myGt, myCropMask, myGrazingMask, mySettlement = _wadiAlluvialDem()
    myPatch = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theTargetParcelHa=1.5,
        theHouseholdCount=12,
        theRegime="scattered",
    )
    myUnpenalized = analyzeMicroInfrastructure(
        theDem=myDem,
        theGeoTransform=myGt,
        thePatchwork=myPatch,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theMaxCanals=0,
        theDrovewaySectors=0,
        theSownInteriorPenalty=1.0,
    )
    myHeadland = analyzeMicroInfrastructure(
        theDem=myDem,
        theGeoTransform=myGt,
        thePatchwork=myPatch,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theMaxCanals=0,
        theDrovewaySectors=0,
        theSownInteriorPenalty=8.0,
    )

    assert len(myHeadland.mFootpaths) == len(myPatch.mParcels)
    assert myHeadland.mMeanFootpathInteriorPct < myUnpenalized.mMeanFootpathInteriorPct


def test_droveways_lower_conflict_under_block_fallow_vs_scattered():
    """Block-fallow allows livestock droveways to exit through fallow, cutting crop conflict."""
    myDem, myGt, myCropMask, myGrazingMask, mySettlement = _wadiAlluvialDem()
    myCommon = dict(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theTargetParcelHa=0.75,
        theHouseholdCount=20,
        theCropShares={"Emmer": 55.0, "Barley": 30.0, "Lentils": 10.0, "Olives": 5.0},
        theFallowFraction=0.50,
    )
    myScatPatch = tessellatePatchworkParcels(theRegime="scattered", **myCommon)
    myBlkPatch = tessellatePatchworkParcels(theRegime="block_fallow", **myCommon)

    myScatInfra = analyzeMicroInfrastructure(myDem, myGt, myScatPatch, mySettlement, theGrazingMask=myGrazingMask, theMaxCanals=0)
    myBlkInfra = analyzeMicroInfrastructure(myDem, myGt, myBlkPatch, mySettlement, theGrazingMask=myGrazingMask, theMaxCanals=0)

    assert len(myScatInfra.mDroveways) >= 4
    assert len(myBlkInfra.mDroveways) >= 4
    assert myBlkInfra.mTotalDrovewayConflictKm < myScatInfra.mTotalDrovewayConflictKm


def test_viticulture_trail_erosion_flags_steep_perennial_paths():
    """Steep perennial harvest trails (olives/grapes, thesis §7.2 p.365) trigger High erosion risk."""
    myRows, myCols, myCellM = 80, 80, 20.0
    myR = np.arange(myRows, dtype=np.float64)[:, None]
    myC = np.arange(myCols, dtype=np.float64)[None, :]
    # Steep eastern hillslope (~8.5 deg) + flatter valley west (~1.1 deg)
    myDem = 20.0 + 0.02 * (myC * myCellM) + 0.15 * np.maximum(0.0, myC - 35.0) * myCellM + 0.01 * myR
    myGt = (1000.0, myCellM, 0.0, 2000.0 + myRows * myCellM, 0.0, -myCellM)
    mySettlement = (1000.0 + 28.0 * myCellM, 2000.0 + 40.0 * myCellM)
    myDist = np.hypot(myC - 40.0, myR - 40.0)
    myCropMask = myDist <= 24.0

    myPatch = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theTargetParcelHa=0.75,
        theHouseholdCount=16,
        theCropShares={"Emmer": 46.66, "Barley": 15.89, "Olives": 6.15, "Grapes": 15.38},
        thePerennialMinSlopeDeg=4.0,
    )
    myInfra = analyzeMicroInfrastructure(
        myDem, myGt, myPatch, mySettlement, theMaxCanals=0, theDrovewaySectors=0
    )

    myHighPaths = [fp for fp in myInfra.mFootpaths if fp.mErosionRisk == "High"]
    assert myInfra.mViticultureHighErosionCount == len(myHighPaths)
    assert myInfra.mViticultureHighErosionCount > 0
    assert all(fp.mCropGroup == "perennial" and fp.mMeanSlopeDeg >= 5.0 for fp in myHighPaths)


def test_traffic_density_accumulates_near_settlement():
    """Footpath traffic raster matches DEM shape and concentrates near the settlement hub."""
    myDem, myGt, myCropMask, myGrazingMask, mySettlement = _wadiAlluvialDem()
    myPatch = tessellatePatchworkParcels(
        theDem=myDem,
        theGeoTransform=myGt,
        theCropMask=myCropMask,
        theSettlementXY=mySettlement,
        theGrazingMask=myGrazingMask,
        theTargetParcelHa=1.0,
    )
    myInfra = analyzeMicroInfrastructure(
        myDem, myGt, myPatch, mySettlement, theGrazingMask=myGrazingMask, theMaxCanals=1
    )

    assert myInfra.mFootpathDensity is not None
    assert myInfra.mFootpathDensity.shape == myDem.shape
    assert myInfra.mFootpathDensity.dtype == np.int32
    assert int(np.max(myInfra.mFootpathDensity)) >= len(myPatch.mParcels) // 2


def test_shuna_dem_window_full_microinfrastructure(shunaDemPath):
    """Run complete Stage 3 micro-infrastructure on the real Tell esh-Shuna North DEM window."""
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

    myCellX, myCellY = abs(myGtWin[1]), abs(myGtWin[5])
    myDzDy, myDzDx = np.gradient(myDemWin, myCellY, myCellX)
    mySlope = np.degrees(np.arctan(np.sqrt(myDzDy ** 2 + myDzDx ** 2)))
    myCropMask = np.isfinite(myDemWin) & (mySlope <= 9.0) & (myDemWin <= -100.0)
    myGrazingMask = np.isfinite(myDemWin) & (~myCropMask) & (mySlope <= 15.0)
    myLeb1Shares = {
        "Emmer": 46.66, "Barley": 15.89, "Einkorn": 11.79,
        "Lentils": 4.13, "Olives": 6.15, "Grapes": 15.38,
    }

    myScatPatch = tessellatePatchworkParcels(
        myDemWin, myGtWin, myCropMask, (mySx, mySy),
        theGrazingMask=myGrazingMask, theTargetParcelHa=0.75,
        theHouseholdCount=40, theRegime="scattered", theCropShares=myLeb1Shares,
    )
    myBlkPatch = tessellatePatchworkParcels(
        myDemWin, myGtWin, myCropMask, (mySx, mySy),
        theGrazingMask=myGrazingMask, theTargetParcelHa=0.75,
        theHouseholdCount=40, theRegime="block_fallow", theCropShares=myLeb1Shares,
    )

    myScatInfra = analyzeMicroInfrastructure(myDemWin, myGtWin, myScatPatch, (mySx, mySy), theGrazingMask=myGrazingMask)
    myBlkInfra = analyzeMicroInfrastructure(myDemWin, myGtWin, myBlkPatch, (mySx, mySy), theGrazingMask=myGrazingMask)

    assert len(myScatInfra.mCanals) >= 1
    assert all(e1 <= e0 + 1e-9 for c in myScatInfra.mCanals for e0, e1 in zip(c.mElevationsM, c.mElevationsM[1:]))
    assert myScatInfra.mIrrigatedAreaHa > 0.0
    assert len(myScatInfra.mFootpaths) == len(myScatPatch.mParcels)
    assert len(myScatInfra.mDroveways) >= 3
    assert myBlkInfra.mTotalDrovewayConflictKm < myScatInfra.mTotalDrovewayConflictKm
