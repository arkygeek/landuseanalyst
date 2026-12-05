"""
laregional_agentic.py — Stage 4B Regional Multi-Site Pasture Competition Engine
(pure Python: ``math``).

Models Bronze / Chalcolithic pastoral hinterland overlap between neighbouring
settlements when site catchments expand toward adjacent tells (thesis Ch. 6).
Computes exact circle-lens overlap areas, multi-site union exclusion fractions,
regional stocking pressure ratios, induced seasonal transhumance extensions,
and fallow-manuring attenuation when mobile flocks are pushed onto distant
steppe or upland pastures.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Dict, List, Optional, Tuple


@dataclass
class LaSiteCatchmentNode:
    """Regional settlement node with spatial coordinates and catchment radii."""

    mSiteId: int
    mName: str
    mX: float
    mY: float
    mPopulation: float = 120.0
    mHerdUnits: float = 0.0
    mArableRadiusKm: float = 0.90
    mPastureRadiusKm: float = 3.50
    mGrazingDemandHa: float = 0.0
    mSiteSizeHa: Optional[float] = None
    mIsFocal: bool = False

    def effectivePastureRadiusKm(self) -> float:
        """Return outer pasture radius, clamped outside the arable core."""
        myArable = max(0.25, float(self.mArableRadiusKm))
        myPasture = float(self.mPastureRadiusKm)
        if myPasture <= 0.0:
            myPop = max(10.0, float(self.mPopulation))
            myPasture = max(1.8, myArable + 1.2 * math.sqrt(myPop / 120.0))
        return max(myArable + 0.35, myPasture)

    def effectiveGrazingDemandHa(self) -> float:
        """Estimate annual grazing territory demand in hectares."""
        if float(self.mGrazingDemandHa) > 0.0:
            return float(self.mGrazingDemandHa)
        if float(self.mHerdUnits) > 0.0:
            return float(self.mHerdUnits) * 1.6
        return max(40.0, float(self.mPopulation) * 1.15)

    def toDict(self) -> Dict:
        myPastureKm = self.effectivePastureRadiusKm()
        return {
            "siteId": int(self.mSiteId),
            "name": self.mName,
            "x": round(self.mX, 2),
            "y": round(self.mY, 2),
            "population": round(self.mPopulation, 1),
            "herdUnits": round(self.mHerdUnits, 1),
            "arableRadiusKm": round(self.mArableRadiusKm, 3),
            "pastureRadiusKm": round(myPastureKm, 3),
            "pastureAreaHa": round(math.pi * (myPastureKm * 1000.0) ** 2 / 10000.0, 1),
            "grazingDemandHa": round(self.effectiveGrazingDemandHa(), 1),
            "siteSizeHa": round(self.mSiteSizeHa, 2) if self.mSiteSizeHa is not None else None,
            "isFocal": bool(self.mIsFocal),
        }


@dataclass
class LaPastoralCompetitionPair:
    """Pairwise pasture catchment overlap between focal site and one neighbor."""

    mOtherSiteId: int
    mOtherSiteName: str
    mDistanceKm: float
    mFocalPastureRadiusKm: float
    mOtherPastureRadiusKm: float
    mOverlapAreaHa: float
    mFocalOverlapSharePct: float
    mFocalGrazingPressureRatio: float
    mTranshumanceExtensionMonths: int
    mConflictRisk: str
    mFocalPointXY: Tuple[float, float]
    mOtherPointXY: Tuple[float, float]
    mOtherPopulation: float = 120.0
    mOtherGrazingDemandHa: float = 0.0

    def toDict(self) -> Dict:
        return {
            "otherSiteId": int(self.mOtherSiteId),
            "otherSiteName": self.mOtherSiteName,
            "distanceKm": round(self.mDistanceKm, 3),
            "focalPastureRadiusKm": round(self.mFocalPastureRadiusKm, 3),
            "otherPastureRadiusKm": round(self.mOtherPastureRadiusKm, 3),
            "overlapAreaHa": round(self.mOverlapAreaHa, 1),
            "focalOverlapSharePct": round(self.mFocalOverlapSharePct, 2),
            "focalGrazingPressureRatio": round(self.mFocalGrazingPressureRatio, 3),
            "transhumanceExtensionMonths": int(self.mTranshumanceExtensionMonths),
            "conflictRisk": self.mConflictRisk,
            "otherPopulation": round(self.mOtherPopulation, 1),
            "otherGrazingDemandHa": round(self.mOtherGrazingDemandHa, 1),
        }


@dataclass
class LaRegionalPastureCompetitionResult:
    """Settlement-centered multi-site pasture overlap and mobility pressure summary."""

    mFocalSiteId: int
    mFocalSiteName: str
    mFocalPastureRadiusKm: float
    mFocalPastureAreaHa: float
    mFocalArableRadiusKm: float
    mFocalGrazingDemandHa: float
    mSearchRadiusKm: float
    mNeighborCount: int
    mCompetingNeighbors: List[LaPastoralCompetitionPair] = field(default_factory=list)
    mNeighborNodes: List[LaSiteCatchmentNode] = field(default_factory=list)
    mUniqueOverlapAreaHa: float = 0.0
    mEffectiveExclusivePastureHa: float = 0.0
    mExclusivePastureSharePct: float = 100.0
    mRegionalStockingPressureRatio: float = 1.0
    mBaseTranshumanceMonths: int = 5
    mRecommendedTranshumanceMonths: int = 5
    mRecommendedFallowManureScale: float = 1.0
    mRecommendedSatelliteCount: int = 0
    mSummaryNote: str = ""

    def toDict(self) -> Dict:
        return {
            "focalSiteId": int(self.mFocalSiteId),
            "focalSiteName": self.mFocalSiteName,
            "focalPastureRadiusKm": round(self.mFocalPastureRadiusKm, 3),
            "focalPastureAreaHa": round(self.mFocalPastureAreaHa, 1),
            "focalArableRadiusKm": round(self.mFocalArableRadiusKm, 3),
            "focalGrazingDemandHa": round(self.mFocalGrazingDemandHa, 1),
            "searchRadiusKm": round(self.mSearchRadiusKm, 2),
            "neighborCount": int(self.mNeighborCount),
            "competingNeighbors": [p.toDict() for p in self.mCompetingNeighbors],
            "neighbors": [n.toDict() for n in self.mNeighborNodes],
            "uniqueOverlapAreaHa": round(self.mUniqueOverlapAreaHa, 1),
            "effectiveExclusivePastureHa": round(self.mEffectiveExclusivePastureHa, 1),
            "exclusivePastureSharePct": round(self.mExclusivePastureSharePct, 2),
            "regionalStockingPressureRatio": round(self.mRegionalStockingPressureRatio, 3),
            "baseTranshumanceMonths": int(self.mBaseTranshumanceMonths),
            "recommendedTranshumanceMonths": int(self.mRecommendedTranshumanceMonths),
            "recommendedFallowManureScale": round(self.mRecommendedFallowManureScale, 3),
            "recommendedSatelliteCount": int(self.mRecommendedSatelliteCount),
            "summaryNote": self.mSummaryNote,
        }


def _circleOverlapHa(theDistM: float, theRadiusAM: float, theRadiusBM: float) -> float:
    """Exact area of intersection (in hectares) of two planar circles."""
    myD = max(0.0, float(theDistM))
    myR1 = max(0.0, float(theRadiusAM))
    myR2 = max(0.0, float(theRadiusBM))
    if myR1 <= 0.0 or myR2 <= 0.0 or myD >= (myR1 + myR2):
        return 0.0
    if myD <= abs(myR1 - myR2):
        myMinR = min(myR1, myR2)
        return math.pi * myMinR * myMinR / 10000.0

    myCos1 = max(-1.0, min(1.0, (myD * myD + myR1 * myR1 - myR2 * myR2) / (2.0 * myD * myR1)))
    myCos2 = max(-1.0, min(1.0, (myD * myD + myR2 * myR2 - myR1 * myR1) / (2.0 * myD * myR2)))
    myTerm = max(
        0.0,
        (-myD + myR1 + myR2) * (myD + myR1 - myR2) * (myD - myR1 + myR2) * (myD + myR1 + myR2),
    )
    myAreaM2 = myR1 * myR1 * math.acos(myCos1) + myR2 * myR2 * math.acos(myCos2) - 0.5 * math.sqrt(myTerm)
    return max(0.0, myAreaM2 / 10000.0)


def _diskUnionOverlapFraction(
    theFocalX: float,
    theFocalY: float,
    theFocalRM: float,
    theNeighbors: List[Tuple[float, float, float]],
    theSamples: int = 41,
) -> float:
    """Estimate fraction of focal pasture disk overlapped by neighboring disks."""
    if theFocalRM <= 0.0 or not theNeighbors:
        return 0.0
    myStep = (2.0 * theFocalRM) / float(theSamples)
    myR2 = theFocalRM * theFocalRM
    myNbSq = [(nx, ny, nr * nr) for nx, ny, nr in theNeighbors if nr > 0.0]
    myTotalPts = 0
    myOverlapPts = 0
    for ix in range(theSamples):
        myX = theFocalX - theFocalRM + (ix + 0.5) * myStep
        myDx = myX - theFocalX
        for iy in range(theSamples):
            myY = theFocalY - theFocalRM + (iy + 0.5) * myStep
            myDy = myY - theFocalY
            if myDx * myDx + myDy * myDy > myR2:
                continue
            myTotalPts += 1
            for nx, ny, nr2 in myNbSq:
                if (myX - nx) ** 2 + (myY - ny) ** 2 <= nr2:
                    myOverlapPts += 1
                    break
    if myTotalPts <= 0:
        return 0.0
    return float(myOverlapPts) / float(myTotalPts)


def _classifyConflictRisk(theOverlapSharePct: float, theDistanceKm: float, theCombinedRadiusKm: float) -> str:
    """Categorize pasture squeeze intensity from overlap share and proximity."""
    if theOverlapSharePct >= 30.0 or theDistanceKm <= 0.65 * theCombinedRadiusKm:
        return "severe"
    if theOverlapSharePct >= 12.0 or theOverlapSharePct > 0.0:
        return "moderate"
    if theDistanceKm <= theCombinedRadiusKm * 1.25:
        return "low"
    return "none"


def _deduplicateNeighbors(
    theFocalSite: LaSiteCatchmentNode,
    theCandidates: List[LaSiteCatchmentNode],
    theSearchRadiusKm: float,
    theMinDistinctSiteDistKm: float,
) -> List[Tuple[LaSiteCatchmentNode, float]]:
    """Filter visible candidate sites within radius, collapsing co-located records."""
    myMinDistM = max(0.0, float(theMinDistinctSiteDistKm) * 1000.0)
    myMaxDistM = max(1000.0, float(theSearchRadiusKm) * 1000.0)
    myFocalX = float(theFocalSite.mX)
    myFocalY = float(theFocalSite.mY)

    myRanked = sorted(
        theCandidates,
        key=lambda c: (-float(c.mPopulation), -float(c.mSiteSizeHa or 0.0), int(c.mSiteId)),
    )

    myAccepted: List[Tuple[LaSiteCatchmentNode, float]] = []
    for myCand in myRanked:
        if int(myCand.mSiteId) == int(theFocalSite.mSiteId):
            continue
        myDistM = math.hypot(float(myCand.mX) - myFocalX, float(myCand.mY) - myFocalY)
        if myDistM < myMinDistM or myDistM > myMaxDistM:
            continue
        if any(
            math.hypot(float(myCand.mX) - float(kept.mX), float(myCand.mY) - float(kept.mY)) < myMinDistM
            for kept, _ in myAccepted
        ):
            continue
        myAccepted.append((myCand, myDistM))

    myAccepted.sort(key=lambda pair: (pair[1], int(pair[0].mSiteId)))
    return myAccepted


def analyzeRegionalPastureCompetition(
    theFocalSite: LaSiteCatchmentNode,
    theCandidateSites: List[LaSiteCatchmentNode],
    theSearchRadiusKm: float = 15.0,
    theBaseTranshumanceMonths: int = 5,
    theMinDistinctSiteDistKm: float = 0.15,
) -> LaRegionalPastureCompetitionResult:
    """
    Evaluate multi-site grazing catchment competition around a focal settlement.

    :param theFocalSite: Focal settlement catchment node.
    :param theCandidateSites: Neighbouring settlements (same planar CRS).
    :param theSearchRadiusKm: Maximum inter-site distance to inspect (km).
    :param theBaseTranshumanceMonths: Focal single-site transhumance baseline (months/yr).
    :param theMinDistinctSiteDistKm: Minimum inter-site spacing to treat two records
        as distinct archaeological sites rather than alternate scenarios of the same tell.
    :return: Complete :class:`LaRegionalPastureCompetitionResult`.
    """
    mySearchKm = max(1.0, float(theSearchRadiusKm))
    myBaseTransh = max(0, min(12, int(theBaseTranshumanceMonths)))
    myFocalPastureKm = theFocalSite.effectivePastureRadiusKm()
    myFocalPastureM = myFocalPastureKm * 1000.0
    myFocalPastureHa = math.pi * myFocalPastureM * myFocalPastureM / 10000.0
    myFocalDemandHa = theFocalSite.effectiveGrazingDemandHa()

    myNeighbors = _deduplicateNeighbors(
        theFocalSite, theCandidateSites, mySearchKm, theMinDistinctSiteDistKm
    )

    myPairs: List[LaPastoralCompetitionPair] = []
    myOverlapNeighborsForUnion: List[Tuple[float, float, float]] = []
    mySharedDemandInFocalHa = 0.0

    for myNb, myDistM in myNeighbors:
        myNbPastureKm = myNb.effectivePastureRadiusKm()
        myNbPastureM = myNbPastureKm * 1000.0
        myNbPastureHa = max(1.0, math.pi * myNbPastureM * myNbPastureM / 10000.0)
        myNbDemandHa = myNb.effectiveGrazingDemandHa()

        myOverlapHa = _circleOverlapHa(myDistM, myFocalPastureM, myNbPastureM)
        mySharePct = (100.0 * myOverlapHa / myFocalPastureHa) if myFocalPastureHa > 0.0 else 0.0
        myNbFracOfOwn = myOverlapHa / myNbPastureHa if myNbPastureHa > 0.0 else 0.0
        if myOverlapHa > 0.0:
            myOverlapNeighborsForUnion.append((myNb.mX, myNb.mY, myNbPastureM))
            mySharedDemandInFocalHa += myNbDemandHa * myNbFracOfOwn

        myCombinedDemand = myFocalDemandHa * (myOverlapHa / max(1.0, myFocalPastureHa)) + myNbDemandHa * myNbFracOfOwn
        myPairPressure = (myCombinedDemand / myOverlapHa) if myOverlapHa > 1.0 else (0.0 if myDistM > myFocalPastureM + myNbPastureM else 2.0)

        myExtraMonths = min(4, int(round(mySharePct / 14.0)))
        myDistKm = myDistM / 1000.0
        myRisk = _classifyConflictRisk(mySharePct, myDistKm, myFocalPastureKm + myNbPastureKm)

        myPairs.append(
            LaPastoralCompetitionPair(
                mOtherSiteId=int(myNb.mSiteId),
                mOtherSiteName=myNb.mName,
                mDistanceKm=myDistKm,
                mFocalPastureRadiusKm=myFocalPastureKm,
                mOtherPastureRadiusKm=myNbPastureKm,
                mOverlapAreaHa=myOverlapHa,
                mFocalOverlapSharePct=mySharePct,
                mFocalGrazingPressureRatio=myPairPressure,
                mTranshumanceExtensionMonths=myExtraMonths,
                mConflictRisk=myRisk,
                mFocalPointXY=(theFocalSite.mX, theFocalSite.mY),
                mOtherPointXY=(myNb.mX, myNb.mY),
                mOtherPopulation=myNb.mPopulation,
                mOtherGrazingDemandHa=myNbDemandHa,
            )
        )

    myUnionFrac = _diskUnionOverlapFraction(
        theFocalSite.mX, theFocalSite.mY, myFocalPastureM, myOverlapNeighborsForUnion
    )
    myUniqueOverlapHa = myFocalPastureHa * myUnionFrac
    myEffectiveExclusiveHa = max(0.0, myFocalPastureHa - myUniqueOverlapHa)
    myExclusiveSharePct = 100.0 * (1.0 - myUnionFrac)

    myEffectiveCapacityHa = max(1.0, myEffectiveExclusiveHa + 0.5 * myUniqueOverlapHa)
    myTotalPressureDemandHa = myFocalDemandHa + 0.5 * mySharedDemandInFocalHa
    myStockingPressure = myTotalPressureDemandHa / myEffectiveCapacityHa

    myOverlapPct = 100.0 * myUnionFrac
    myRegionalTranshExt = min(
        6,
        int(round(myOverlapPct / 15.0 + max(0.0, myStockingPressure - 1.0) * 1.5)),
    )
    myRecTransh = min(12, myBaseTransh + myRegionalTranshExt)

    myBaseRetention = max(0.25, 1.0 - (myBaseTransh / 12.0) * 0.65)
    myRecRetention = max(0.25, 1.0 - (myRecTransh / 12.0) * 0.65)
    myManureScale = myRecRetention / myBaseRetention if myBaseRetention > 0.0 else 1.0

    mySatCount = max(0, int(round(myOverlapPct / 22.0 + (1 if myStockingPressure > 1.1 else 0))))
    myCompetingNodes = [nb for nb, _ in myNeighbors]

    mySevereCount = sum(1 for p in myPairs if p.mConflictRisk == "severe")
    myNote = (
        f"Inspected {len(myPairs)} neighbour settlements within {mySearchKm:.1f} km of {theFocalSite.mName}: "
        f"{myUniqueOverlapHa:.0f} ha ({myOverlapPct:.1f}%) of {myFocalPastureHa:.0f} ha pasture overlapping "
        f"({mySevereCount} severe), stocking pressure {myStockingPressure:.2f}x, "
        f"pushing transhumance {myBaseTransh} -> {myRecTransh} mo/yr "
        f"(resident fallow manure retention {myManureScale:.2f}x)."
    )

    return LaRegionalPastureCompetitionResult(
        mFocalSiteId=int(theFocalSite.mSiteId),
        mFocalSiteName=theFocalSite.mName,
        mFocalPastureRadiusKm=myFocalPastureKm,
        mFocalPastureAreaHa=myFocalPastureHa,
        mFocalArableRadiusKm=float(theFocalSite.mArableRadiusKm),
        mFocalGrazingDemandHa=myFocalDemandHa,
        mSearchRadiusKm=mySearchKm,
        mNeighborCount=len(myPairs),
        mCompetingNeighbors=myPairs,
        mNeighborNodes=myCompetingNodes,
        mUniqueOverlapAreaHa=myUniqueOverlapHa,
        mEffectiveExclusivePastureHa=myEffectiveExclusiveHa,
        mExclusivePastureSharePct=myExclusiveSharePct,
        mRegionalStockingPressureRatio=myStockingPressure,
        mBaseTranshumanceMonths=myBaseTransh,
        mRecommendedTranshumanceMonths=myRecTransh,
        mRecommendedFallowManureScale=myManureScale,
        mRecommendedSatelliteCount=mySatCount,
        mSummaryNote=myNote,
    )
