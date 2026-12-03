"""
Run all 108 Tell esh-Shuna North thesis scenarios through the four
calculation modes and write a wide CSV plus a Markdown summary.

Usage (from the repo root):
    HOME=/tmp QT_QPA_PLATFORM=offscreen \\
    PYTHONPATH=/usr/share/qgis/python/plugins:. \\
    python3 la/scripts/benchmark_thesis_scenarios.py [outputDir]

Columns follow the 2026-11-27 benchmark (``shuna_108_scenarios_four_methods.csv``)
so old and new runs can be diffed directly.
"""

import csv
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from la.test.utilities import get_qgis_app  # noqa: E402

get_qgis_app()

from la.gui.lascenariocontroller import LaScenarioController  # noqa: E402
from la.lib.lautils import LaUtils  # noqa: E402

SCENARIO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "thesis_scenarios"))
ANIMALS = ["Sheep", "Goat", "Cow", "Pig"]
# (prefix, includeDairy, baseOnPlants)
MODES = [("AF_DS", False, False), ("AF_ID", True, False), ("PF_ID", True, True), ("PF_DS", False, True)]
PERIOD_ORDER = {"chalcolithic": 0, "eeb1": 1, "leb1": 2}


def _modeColumns(thePrefix):
    myCols = ["crops_pct", "wild_plants_pct", "tame_meat_pct", "dairy_pct", "wild_meat_pct",
              "crop_sown_ha", "crop_fallow_ha", "crop_total_ha"]
    myCols += [f"{a.lower()}_graze_ha" for a in ANIMALS]
    myCols += ["graze_total_ha", "total_land_ha"]
    return [f"{thePrefix}_{c}" for c in myCols]


def _runMode(thePath, theIncludeDairy, theBaseOnPlants):
    myController = LaScenarioController()
    myController.loadScenario(thePath)
    myModel = myController.mModel
    myModel.mIncludeDairy = theIncludeDairy
    myModel.mBaseOnPlants = theBaseOnPlants
    if theIncludeDairy:
        myLabels = (myModel.doCalcsPlantsFirstIncludeDairy() if theBaseOnPlants
                    else myModel.doCalcsAnimalsFirstIncludeDairy())
    else:
        myLabels = (myModel.doCalcsPlantsFirstDairySeparate() if theBaseOnPlants
                    else myModel.doCalcsAnimalsFirstDairySeparate())
    mySown = sum(myModel.mAreaTargetsCropsSownMap.values())
    myFallow = sum(myModel.mAreaTargetsCropsFallowMap.values())
    myCropTotal = sum(myModel.mAreaTargetsCropsMap.values())
    myGraze = {a: 0.0 for a in ANIMALS}
    for myGuid, myHa in myModel.mAreaTargetsAnimalsMap.items():
        myAnimal = LaUtils.getAnimal(myGuid)
        if myAnimal is not None and myAnimal.name in myGraze:
            myGraze[myAnimal.name] += myHa
    myGrazeTotal = sum(myModel.mAreaTargetsAnimalsMap.values())
    myRow = [myLabels.cropsPortionPct, myLabels.wildPlantsPortionPct, myLabels.tameMeatPortionPct,
             myLabels.dairyPortionPct, myLabels.wildAnimalPortionPct, mySown, myFallow, myCropTotal]
    myRow += [myGraze[a] for a in ANIMALS]
    myRow += [myGrazeTotal, myCropTotal + myGrazeTotal]
    myMeta = {
        "period": myModel.mPeriod,
        "population": myModel.mPopulation,
        "animal_diet_pct": myModel.mDietPercent,
        "dairy_util_pct": myModel.mDairyUtilisation,
        "feed_used": "No" if "no feed" in myModel.mName else "Yes",
        "settlement_mcal": myLabels.megaCaloriesSettlementAnnual / 1000.0,
    }
    LaUtils.clearRegistries()
    return myMeta, [round(float(v), 2) for v in myRow]


def _sortKey(theName):
    myMatch = re.match(r"shuna_(\w+?)_s(\d+)\.xml", theName)
    return (PERIOD_ORDER.get(myMatch.group(1), 9), int(myMatch.group(2)))


def main(theOutputDir):
    os.makedirs(theOutputDir, exist_ok=True)
    myFiles = sorted((f for f in os.listdir(SCENARIO_DIR) if re.match(r"shuna_\w+_s\d+\.xml$", f)), key=_sortKey)
    myHeader = ["scenario_file", "period", "scenario_num", "population", "animal_diet_pct", "dairy_util_pct",
                "feed_used", "settlement_mcal"]
    for myPrefix, _, _ in MODES:
        myHeader += _modeColumns(myPrefix)
    myRows = []
    for myName in myFiles:
        myPath = os.path.join(SCENARIO_DIR, myName)
        myValues = []
        myMeta = None
        for _, myIncludeDairy, myBaseOnPlants in MODES:
            myMeta, myModeValues = _runMode(myPath, myIncludeDairy, myBaseOnPlants)
            myValues += myModeValues
        myNum = "S" + re.search(r"_s(\d+)", myName).group(1)
        myRows.append([myName, myMeta["period"], myNum, myMeta["population"], myMeta["animal_diet_pct"],
                       myMeta["dairy_util_pct"], myMeta["feed_used"], round(myMeta["settlement_mcal"], 2)]
                      + myValues)
        print(myName, "done")
    myCsv = os.path.join(theOutputDir, "shuna_108_scenarios_four_methods.csv")
    with open(myCsv, "w", newline="", encoding="utf-8") as f:
        myWriter = csv.writer(f)
        myWriter.writerow(myHeader)
        myWriter.writerows(myRows)
    print("Wrote", myCsv)
    return myCsv


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.getcwd())
