"""
lareports.py - HTML report generation for the Landuse Analyst plugin.

Produces a thesis-style report layout for QTextBrowser, which is what
QGIS ships natively on every platform. Charts are generated via matplotlib
(also bundled with QGIS everywhere) → PNG → base64 → inline <img> tags,
so they render through QTextBrowser without needing PyQtWebEngine.

This means end users get the full report — tables AND charts — with zero
extra setup on any QGIS install.
"""

from typing import Dict, List, Tuple, Optional
from typing import TYPE_CHECKING

from la.lib.lautils import LaUtils
from la.lib.lamodel import LaModel

if TYPE_CHECKING:
    from la.lib.lamodel import LaModel


# Palette — keep close to the thesis figure
_BLUE_HEADER_BG  = "#3B5A8C"   # dark blue title bars
_BLUE_PANEL_BG   = "#E6ECF5"   # light blue panel fill
_GREEN_HEADER_BG  = "#5C7A4C"   # green section title (selections panel)
_GREEN_PANEL_BG   = "#E0EAD5"
_ORANGE_HEADER_BG = "#B85D19"   # warm terracotta header (wool / secondary products)
_TEAL_HEADER_BG   = "#2E6F73"   # earthy teal header (landscape & labor / transhumance)
_ROW_ALT         = "#F2F5FA"
_SUBTOTAL_BG     = "#CFDBEF"
_HEADER_TEXT     = "white"
_MUTED           = "#666666"

# Categorical palettes for charts
_PALETTE_DIET      = ["#4CAF50", "#E65100", "#FFB300"]                         # plants / meat / dairy
_PALETTE_BREAKDOWN = ["#E65100", "#8D6E63", "#FFB300", "#A5D6A7", "#388E3C"]   # tame meat / wild meat / dairy / wild plants / crops
_PALETTE_ANIMALS   = ["#5C6BC0", "#EF5350", "#FFA726", "#26A69A", "#AB47BC", "#8D6E63"]
_PALETTE_CROPS     = ["#66BB6A", "#9CCC65", "#D4E157", "#FFEE58", "#FFCA28",
                      "#FFA726", "#FF7043", "#8D6E63", "#A1887F", "#BCAAA4", "#CFD8DC"]


def _sectionTitle(theTitle: str, theColor: str = _BLUE_HEADER_BG) -> str:
    """Heavy title bar that introduces a top-level section."""
    return (
        f'<table width="100%" cellpadding="6" cellspacing="0" border="0" '
        f'style="margin-top:14px; border-collapse:collapse;">'
        f'<tr bgcolor="{theColor}"><td style="color:{_HEADER_TEXT}; font-weight:bold; '
        f'font-size:12pt;">{theTitle}</td></tr></table>'
    )


def _styledTable(
    theHeaders: List[str],
    theRows: List[List[str]],
    theFooter: Optional[List[str]] = None,
    theNumericFromColumn: int = 1,
    theHeaderColor: str = _BLUE_HEADER_BG,
) -> str:
    """Build a consistently styled data table.

    :param theHeaders:            Column header labels.
    :param theRows:               Data rows; cells already formatted as strings.
    :param theFooter:             Optional totals row.
    :param theNumericFromColumn:  Columns at this index and beyond are right-aligned.
    :param theHeaderColor:        Header band color.
    """
    myHtml = (
        '<table width="100%" cellpadding="6" cellspacing="0" border="0" '
        'style="border-collapse:collapse; border:1px solid #C0CADD;">'
    )
    # Header row
    myHtml += f'<tr bgcolor="{theHeaderColor}">'
    for myIndex, myLabel in enumerate(theHeaders):
        myAlign = "right" if myIndex >= theNumericFromColumn else "left"
        myHtml += (
            f'<th align="{myAlign}" style="color:{_HEADER_TEXT}; '
            f'font-weight:bold; padding:6px 10px;">{myLabel}</th>'
        )
    myHtml += "</tr>"
    # Body rows
    for myRowIndex, myRow in enumerate(theRows):
        myBg = _ROW_ALT if myRowIndex % 2 else "white"
        myHtml += f'<tr bgcolor="{myBg}">'
        for myColIndex, myCell in enumerate(myRow):
            myAlign = "right" if myColIndex >= theNumericFromColumn else "left"
            myHtml += f'<td align="{myAlign}" style="padding:5px 10px;">{myCell}</td>'
        myHtml += "</tr>"
    # Footer / totals row
    if theFooter is not None:
        myHtml += f'<tr bgcolor="{_SUBTOTAL_BG}">'
        for myColIndex, myCell in enumerate(theFooter):
            myAlign = "right" if myColIndex >= theNumericFromColumn else "left"
            myHtml += (
                f'<td align="{myAlign}" style="padding:6px 10px; '
                f'font-weight:bold; border-top:2px solid #6B7FA0;">{myCell}</td>'
            )
        myHtml += "</tr>"
    myHtml += "</table>"
    return myHtml


def _kvRow(theLabel: str, theValue: str, theBgcolor: str = "white") -> str:
    return (
        f'<tr bgcolor="{theBgcolor}">'
        f'<td style="padding:5px 10px;">{theLabel}</td>'
        f'<td align="right" style="padding:5px 10px; font-weight:bold;">{theValue}</td>'
        f"</tr>"
    )


def _fmtNum(theValue, theDecimals: int = 0) -> str:
    """Format a number with comma thousands separator + N decimals; '—' on None/error."""
    try:
        myValue = float(theValue)
    except (TypeError, ValueError):
        return "—"
    return f"{myValue:,.{theDecimals}f}"


def _safeAttr(theObj, theAttr: str, theDefault=0.0):
    """Pull a (possibly PyQt-property) attribute and coerce to float."""
    try:
        return float(str(getattr(theObj, theAttr, theDefault)))
    except (TypeError, ValueError):
        return float(theDefault) if theDefault is not None else 0.0


# ---------------------------------------------------------------------------
# Chart helpers — matplotlib → PNG → base64 → inline <img>
# ---------------------------------------------------------------------------
# matplotlib ships with every QGIS install (Linux deb/rpm, Windows OSGeo4W,
# macOS bundle, conda-forge), so charts work out of the box for end users
# with no extra setup. We render through Figure + FigureCanvasAgg directly
# (no pyplot) so the chosen matplotlib backend in the running QGIS process
# doesn't affect us.

def _figureToImgTag(theFig, theMaxWidthCss: str = "100%") -> str:
    """Render a matplotlib Figure to a base64-encoded inline <img> tag."""
    import base64
    from io import BytesIO
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    myCanvas = FigureCanvasAgg(theFig)
    myBuffer = BytesIO()
    myCanvas.print_png(myBuffer)
    myEncoded = base64.b64encode(myBuffer.getvalue()).decode("ascii")
    return (
        f'<img src="data:image/png;base64,{myEncoded}" '
        f'style="max-width:{theMaxWidthCss}; vertical-align:top;"/>'
    )


def _chartPie(
    theSlices: List[Tuple[str, float, str]],
    theSize: Tuple[float, float] = (4.5, 4.5),
) -> str:
    """Pie chart with slice labels + autopct."""
    from matplotlib.figure import Figure

    myFiltered = [(l, float(v), c) for l, v, c in theSlices if float(v) > 0]
    if not myFiltered:
        return f'<div style="color:{_MUTED}; font-style:italic;">No data.</div>'

    myFig = Figure(figsize=theSize, facecolor="white", dpi=100)
    myAx = myFig.add_subplot(111)
    myLabels = [l for l, _, _ in myFiltered]
    myValues = [v for _, v, _ in myFiltered]
    myColors = [c for _, _, c in myFiltered]

    _, _, myAutotexts = myAx.pie(
        myValues,
        labels=myLabels,
        colors=myColors,
        autopct="%1.1f%%",
        startangle=90,
        wedgeprops={"edgecolor": "white", "linewidth": 2},
        textprops={"fontsize": 10},
        pctdistance=0.72,
    )
    for myAutoText in myAutotexts:
        myAutoText.set_color("white")
        myAutoText.set_fontweight("bold")
    myAx.set_aspect("equal")
    myFig.tight_layout()
    return _figureToImgTag(myFig)


def _chartHorizontalBars(
    theItems: List[Tuple[str, float, str]],
    theSize: Tuple[float, float] = (6.8, 3.2),
    theValueFmt: str = "{:,.0f}",
) -> str:
    """Horizontal bar chart. Items: (label, value, color)."""
    from matplotlib.figure import Figure

    if not theItems:
        return f'<div style="color:{_MUTED}; font-style:italic;">No data.</div>'

    myFig = Figure(figsize=theSize, facecolor="white", dpi=100)
    myAx = myFig.add_subplot(111)
    myLabels = [item[0] for item in theItems]
    myValues = [float(item[1]) for item in theItems]
    myColors = [item[2] for item in theItems]
    myYPos = list(range(len(theItems)))

    myAx.barh(myYPos, myValues, color=myColors, edgecolor="white", linewidth=1)
    myAx.set_yticks(myYPos)
    myAx.set_yticklabels(myLabels, fontsize=10)
    myAx.invert_yaxis()

    myMax = max(myValues) if myValues else 0
    for myIndex, myValue in enumerate(myValues):
        myAx.text(
            myValue + myMax * 0.01,
            myIndex,
            theValueFmt.format(myValue),
            va="center",
            fontsize=9,
            color="#333",
        )

    myAx.spines["top"].set_visible(False)
    myAx.spines["right"].set_visible(False)
    myAx.tick_params(left=False)
    myAx.set_xlim(0, myMax * 1.18 if myMax > 0 else 1)
    myFig.tight_layout()
    return _figureToImgTag(myFig)


def _chartStackedVerticalBar(
    theStacks: List[Tuple[str, float, str]],
    theSize: Tuple[float, float] = (3.4, 5.4),
    theUnitLabel: str = "",
) -> str:
    """One vertical stacked bar — segments labelled inside, legend on right."""
    from matplotlib.figure import Figure

    myFiltered = [(l, float(v), c) for l, v, c in theStacks if float(v) > 0]
    if not myFiltered:
        return f'<div style="color:{_MUTED}; font-style:italic;">No data.</div>'

    myFig = Figure(figsize=theSize, facecolor="white", dpi=100)
    myAx = myFig.add_subplot(111)
    myTotal = sum(v for _, v, _ in myFiltered)
    myBottom = 0.0
    for myLabel, myValue, myColor in myFiltered:
        myAx.bar(
            0, myValue, bottom=myBottom, color=myColor, edgecolor="white",
            linewidth=1.5, width=0.55, label=myLabel,
        )
        if myValue / myTotal > 0.04:
            myAx.text(
                0, myBottom + myValue / 2.0,
                f"{myValue:,.1f}",
                ha="center", va="center",
                color="white", fontsize=9, fontweight="bold",
            )
        myBottom += myValue

    myAx.set_xticks([])
    if theUnitLabel:
        myAx.set_ylabel(theUnitLabel, fontsize=10)
    myAx.set_xlim(-0.6, 0.6)
    myAx.legend(
        loc="center left", bbox_to_anchor=(1.0, 0.5), fontsize=9, frameon=False,
    )
    myAx.spines["top"].set_visible(False)
    myAx.spines["right"].set_visible(False)
    myFig.tight_layout()
    return _figureToImgTag(myFig)


def _chartGroupedBars(
    theGroupLabels: List[str],
    theSeries: List[Tuple[str, List[float], str]],
    theSize: Tuple[float, float] = (6.2, 3.6),
    theValueFmt: str = "{:,.0f}",
) -> str:
    """Grouped vertical bars (e.g. Adults vs Offspring per animal)."""
    from matplotlib.figure import Figure

    if not theGroupLabels or not theSeries:
        return f'<div style="color:{_MUTED}; font-style:italic;">No data.</div>'

    myFig = Figure(figsize=theSize, facecolor="white", dpi=100)
    myAx = myFig.add_subplot(111)

    myN = len(theGroupLabels)
    myS = len(theSeries)
    myWidth = 0.8 / myS
    myXBase = list(range(myN))

    for myIndex, (myName, myValues, myColor) in enumerate(theSeries):
        myOffset = (myIndex - (myS - 1) / 2.0) * myWidth
        myValsFloat = [float(v) for v in myValues] + [0.0] * (myN - len(myValues))
        myXs = [x + myOffset for x in myXBase]
        myBars = myAx.bar(
            myXs, myValsFloat[:myN], myWidth, color=myColor,
            edgecolor="white", linewidth=1, label=myName,
        )
        for myBar, myVal in zip(myBars, myValsFloat[:myN]):
            if myVal > 0:
                myAx.text(
                    myBar.get_x() + myBar.get_width() / 2,
                    myBar.get_height(),
                    " " + theValueFmt.format(myVal),
                    ha="center", va="bottom", fontsize=8, color="#333",
                )

    myAx.set_xticks(myXBase)
    myAx.set_xticklabels(theGroupLabels, fontsize=10)
    myAx.legend(fontsize=9, loc="upper right", frameon=False)
    myAx.spines["top"].set_visible(False)
    myAx.spines["right"].set_visible(False)
    myAx.tick_params(bottom=False)
    myFig.tight_layout()
    return _figureToImgTag(myFig)


# ---------------------------------------------------------------------------
# Top-level "Model Settings" / Summary + Selections + Diet Composition
# ---------------------------------------------------------------------------
def toHtml(model: "LaModel", theIncludeCharts: bool = True) -> str:
    """Top section: scenario header, summary metrics, selections, and (if
    charts can render) the diet-composition pie panel.

    :param theIncludeCharts: when False (QTextBrowser mode), the SVG pie
        section is replaced with a small tabular fallback so the report
        doesn't show raw SVG text leaks.
    """
    myHtml = _scenarioHeader(model)
    myHtml += _summaryPanel(model)
    myHtml += _selectionsPanel(model)
    if theIncludeCharts:
        myHtml += _dietCompositionPanel(model)
    else:
        myHtml += _dietCompositionTablePanel(model)
    return myHtml


def _scenarioHeader(model: "LaModel") -> str:
    """Thesis-style top strip: settlement name, period, basic dimensions."""
    myName    = getattr(model, "name", "") or "(Unnamed)"
    myPeriod  = getattr(model, "period", "") or ""
    myPop     = int(_safeAttr(model, "population", 0))
    myKcalDay = int(_safeAttr(model, "caloriesPerPersonDaily", 0))

    myMethod = "Plants First" if getattr(model, "baseOnPlants", False) else "Animals First"
    myDairy  = "Included" if getattr(model, "includeDairy", False) else "Calculated Separately"

    myHtml = (
        f'<table width="100%" cellpadding="10" cellspacing="0" border="0" '
        f'style="border-collapse:collapse; background-color:{_BLUE_PANEL_BG}; '
        f'border:1px solid #B4C2D8; margin-bottom:12px;">'
    )
    myHtml += f'<tr bgcolor="{_BLUE_HEADER_BG}">'
    myHtml += (
        f'<td colspan="4" style="color:{_HEADER_TEXT}; font-weight:bold; '
        f'font-size:14pt; padding:10px 14px;">'
        f"Settlement: {myName} &nbsp;&nbsp;·&nbsp;&nbsp; Period: {myPeriod}"
        f"</td></tr>"
    )
    myHtml += (
        f'<tr>'
        f'<td><b>Minimum Population</b></td><td align="right">{myPop}</td>'
        f'<td><b>MCals Person⁻¹ Day⁻¹</b></td>'
        f'<td align="right">{myKcalDay / 1000.0:.3f}</td>'
        f"</tr>"
        f'<tr>'
        f'<td><b>Calculation Method</b></td><td align="right">{myMethod}</td>'
        f'<td><b>Dairy</b></td><td align="right">{myDairy}</td>'
        f"</tr>"
        f'<tr>'
        f'<td><b>Fallow Grazing Used</b></td>'
        f'<td align="right">{_fmtNum(_safeAttr(model, "mFallowMCalAllocated", 0.0))} MCal</td>'
        f'<td><b>Fallow Grazing Available</b></td>'
        f'<td align="right">{_fmtNum(_safeAttr(model, "mFallowMCalPool", 0.0))} MCal</td>'
        f"</tr>"
    )
    myHtml += "</table>"
    return myHtml


def _summaryPanel(model: "LaModel") -> str:
    """Top-right thesis panel: per-person/year, City, Crops/Animals MCal+Ha totals."""
    myDietLabels = getattr(model, "mDietLabels", None)
    if not myDietLabels:
        return _sectionTitle("Diet Summary") + "<p>No calculation results available.</p>"

    myKcalPerPersonDay = _safeAttr(model, "caloriesPerPersonDaily", 0.0)
    myMCalsPerPersonYr = myKcalPerPersonDay * 365.0 / 1000.0
    myCityMCalsYr      = _safeAttr(myDietLabels, "megaCaloriesSettlementAnnual", 0.0)
    myPlantPct         = _safeAttr(myDietLabels, "plantsPortionPct", 0.0)

    # MCals contributions
    myCropMCals      = _safeAttr(myDietLabels, "cropMCalories", 0.0)
    myAnimalMCals    = _safeAttr(myDietLabels, "animalMCalories", 0.0)
    myDairyMCals     = _safeAttr(myDietLabels, "dairyMCalories", 0.0)
    myWildAnimalMCals = _safeAttr(myDietLabels, "wildAnimalMCalories", 0.0)
    myWildPlantMCals  = _safeAttr(myDietLabels, "wildPlantsMCalories", 0.0)
    myDairySurplus    = _safeAttr(myDietLabels, "dairySurplusMCalories", 0.0)

    # Crop area total
    myCropAreaMap   = getattr(model, "mAreaTargetsCropsMap", {}) or {}
    myAnimalAreaMap = getattr(model, "mAreaTargetsAnimalsMap", {}) or {}
    myCropAreaHa    = sum(float(v) for k, v in myCropAreaMap.items() if k != "CommonTarget")
    myAnimalAreaHa  = sum(float(v) for k, v in myAnimalAreaMap.items() if k != "CommonTarget")
    myTotalLandHa   = _safeAttr(myDietLabels, "totalLandNeeded", myCropAreaHa + myAnimalAreaHa)

    myHtml  = _sectionTitle("Diet Summary")
    myHtml += (
        '<table width="100%" cellpadding="6" cellspacing="0" border="0" '
        'style="border-collapse:collapse; border:1px solid #C0CADD;">'
    )
    myHtml += _kvRow("MCals Person⁻¹ Year⁻¹", _fmtNum(myMCalsPerPersonYr, 1))
    myHtml += _kvRow("City MCals Year⁻¹",     _fmtNum(myCityMCalsYr, 0), _ROW_ALT)
    myHtml += _kvRow("Overall Plant Contribution", f"{myPlantPct:.2f}%")
    myHtml += "</table>"

    # MCals + Area combined table
    myHtml += '<br/>'
    myMCalRows = [
        ["Crops (Human + Animal)", _fmtNum(myCropMCals, 0),   _fmtNum(myCropAreaHa, 2)],
        ["Animals",                _fmtNum(myAnimalMCals, 0), _fmtNum(myAnimalAreaHa, 2)],
        ["Dairy",                  _fmtNum(myDairyMCals, 0),  "—"],
        ["Wild Meat",              _fmtNum(myWildAnimalMCals, 0), "—"],
        ["Wild Plants",            _fmtNum(myWildPlantMCals, 0),  "—"],
    ]
    myTotalMCals = myCropMCals + myAnimalMCals + myDairyMCals + myWildAnimalMCals + myWildPlantMCals
    myFooter = ["Total", _fmtNum(myTotalMCals, 0), _fmtNum(myTotalLandHa, 2)]
    myHtml += _styledTable(
        theHeaders=["Source", "MCals", "Area (Ha)"],
        theRows=myMCalRows,
        theFooter=myFooter,
        theNumericFromColumn=1,
    )

    if myDairySurplus > 0:
        myHtml += (
            f'<p style="color:{_MUTED}; font-style:italic; margin-top:6px;">'
            f"Dairy Surplus: {_fmtNum(myDairySurplus, 0)} MCals</p>"
        )

    return myHtml


def _selectionsPanel(model: "LaModel") -> str:
    """Mirror the thesis left panel: crop and animal selections with their %."""
    myHtml = _sectionTitle("Selections", _GREEN_HEADER_BG)

    # Two side-by-side tables: crops on the left, animals on the right.
    myCropRows: List[List[str]] = []
    for myCropGuid, myParamGuid in (getattr(model, "mCropsMap", {}) or {}).items():
        myCrop      = LaUtils.getCrop(myCropGuid)
        myCropParam = LaUtils.getCropParameter(myParamGuid) if myParamGuid else None
        myName  = myCrop.name if myCrop else "(unknown)"
        myShare = _safeAttr(myCropParam, "percentTameCrop", 0.0) if myCropParam else 0.0
        myCropRows.append([myName, f"{myShare:.2f}%"])

    myAnimalRows: List[List[str]] = []
    for myAnimalGuid, myParamGuid in (getattr(model, "mAnimalsMap", {}) or {}).items():
        myAnimal       = LaUtils.getAnimal(myAnimalGuid)
        myAnimalParam  = LaUtils.getAnimalParameter(myParamGuid) if myParamGuid else None
        myName  = myAnimal.name if myAnimal else "(unknown)"
        myShare = _safeAttr(myAnimalParam, "percentTameMeat", 0.0) if myAnimalParam else 0.0
        myAnimalRows.append([myName, f"{myShare:.2f}%"])

    myHtml += (
        '<table width="100%" cellpadding="0" cellspacing="10" border="0" '
        'style="border-collapse:separate;"><tr>'
        '<td valign="top" width="50%">'
    )
    myHtml += _styledTable(
        theHeaders=["Crop Selection", "Share"],
        theRows=myCropRows,
        theHeaderColor=_GREEN_HEADER_BG,
    )
    myHtml += '</td><td valign="top" width="50%">'
    myHtml += _styledTable(
        theHeaders=["Animal Selection", "Share"],
        theRows=myAnimalRows,
        theHeaderColor=_GREEN_HEADER_BG,
    )
    myHtml += '</td></tr></table>'

    # Settings sub-block (sliders + dairy)
    myMeatPct  = _safeAttr(model, "meatPercent", 0.0)
    myCropPct  = _safeAttr(model, "cropPercent", 0.0)
    myDietPct  = _safeAttr(model, "dietPercent", 0.0)
    myDairyUt  = _safeAttr(model, "dairyUtilisation", 0.0)
    myLimitOn  = bool(getattr(model, "limitDairy", False))
    myLimitPct = _safeAttr(model, "limitDairyPercent", 100.0)

    myHtml += '<br/>'
    myHtml += (
        '<table width="100%" cellpadding="6" cellspacing="0" border="0" '
        'style="border-collapse:collapse; border:1px solid #C0CADD;">'
    )
    myHtml += _kvRow("All Meat % (animal share of diet)", f"{myDietPct:.1f}%")
    myHtml += _kvRow("Domestic Animal Contribution",       f"{myMeatPct:.1f}%", _ROW_ALT)
    myHtml += _kvRow("Domestic Crop Contribution",         f"{myCropPct:.1f}%")
    myHtml += _kvRow("Dairy Utilisation",                  f"{myDairyUt:.1f}%", _ROW_ALT)
    myHtml += _kvRow("Dairy Limit", f"Limited to {myLimitPct:.0f}%" if myLimitOn else "Not Limited")
    myHtml += '</table>'

    return myHtml


def _dietCompositionPanel(model: "LaModel") -> str:
    """Two pie charts mirroring the thesis figure: top-level diet split
    (Plants / Meat / Dairy) and detailed breakdown."""
    myDietLabels = getattr(model, "mDietLabels", None)
    if not myDietLabels:
        return ""

    myPlantsPct      = _safeAttr(myDietLabels, "plantsPortionPct", 0.0)
    myDairyPct       = _safeAttr(myDietLabels, "dairyPortionPct", 0.0)
    myCropsPct       = _safeAttr(myDietLabels, "cropsPortionPct", 0.0)
    myTameMeatPct    = _safeAttr(myDietLabels, "tameMeatPortionPct", 0.0)
    myWildAnimalPct  = _safeAttr(myDietLabels, "wildAnimalPortionPct", 0.0)
    myWildPlantsPct  = _safeAttr(myDietLabels, "wildPlantsPortionPct", 0.0)
    myMeatPct        = myTameMeatPct + myWildAnimalPct

    myPiePlants = _chartPie(
        [
            ("Plants",  myPlantsPct,           _PALETTE_DIET[0]),
            ("Meat",    myMeatPct,             _PALETTE_DIET[1]),
            ("Dairy",   myDairyPct,            _PALETTE_DIET[2]),
        ],
        theSize=(4.0, 4.0),
    )
    myPieBreakdown = _chartPie(
        [
            ("Domestic Meat", myTameMeatPct,   _PALETTE_BREAKDOWN[0]),
            ("Wild Meat",     myWildAnimalPct, _PALETTE_BREAKDOWN[1]),
            ("Dairy",         myDairyPct,      _PALETTE_BREAKDOWN[2]),
            ("Wild Plants",   myWildPlantsPct, _PALETTE_BREAKDOWN[3]),
            ("Crops",         myCropsPct,      _PALETTE_BREAKDOWN[4]),
        ],
        theSize=(4.0, 4.0),
    )

    myHtml  = _sectionTitle("Diet Composition")
    myHtml += (
        '<table width="100%" cellpadding="10" cellspacing="0" border="0">'
        '<tr>'
        f'<td align="center" valign="top" width="50%">'
        f'<div style="font-weight:bold; margin-bottom:6px;">Diet Split</div>'
        f'{myPiePlants}</td>'
        f'<td align="center" valign="top" width="50%">'
        f'<div style="font-weight:bold; margin-bottom:6px;">Detailed Breakdown</div>'
        f'{myPieBreakdown}</td>'
        '</tr></table>'
    )
    return myHtml


def _dietCompositionTablePanel(model: "LaModel") -> str:
    """Tabular fallback for QTextBrowser mode (where SVG can't render)."""
    myDietLabels = getattr(model, "mDietLabels", None)
    if not myDietLabels:
        return ""

    myPlantsPct      = _safeAttr(myDietLabels, "plantsPortionPct", 0.0)
    myAnimalPct      = _safeAttr(myDietLabels, "animalPortionPct", 0.0)
    myDairyPct       = _safeAttr(myDietLabels, "dairyPortionPct", 0.0)
    myCropsPct       = _safeAttr(myDietLabels, "cropsPortionPct", 0.0)
    myTameMeatPct    = _safeAttr(myDietLabels, "tameMeatPortionPct", 0.0)
    myWildAnimalPct  = _safeAttr(myDietLabels, "wildAnimalPortionPct", 0.0)
    myWildPlantsPct  = _safeAttr(myDietLabels, "wildPlantsPortionPct", 0.0)

    myHtml  = _sectionTitle("Diet Composition")
    myHtml += _styledTable(
        theHeaders=["Top-level Split", "% of Diet"],
        theRows=[
            ["Plants",        f"{myPlantsPct:.2f}%"],
            ["Domestic Meat", f"{myTameMeatPct:.2f}%"],
            ["Dairy",         f"{myDairyPct:.2f}%"],
            ["Wild Meat",     f"{myWildAnimalPct:.2f}%"],
        ],
        theFooter=["Animal Total", f"{myAnimalPct + myDairyPct:.2f}%"],
    )
    myHtml += "<br/>"
    myHtml += _styledTable(
        theHeaders=["Plant Breakdown", "% of Diet"],
        theRows=[
            ["Domestic Crops", f"{myCropsPct:.2f}%"],
            ["Wild Plants",    f"{myWildPlantsPct:.2f}%"],
        ],
        theFooter=["Plant Total", f"{myPlantsPct:.2f}%"],
    )
    return myHtml


# ---------------------------------------------------------------------------
# Per-item target tables — Calorie, Production, Area × Crop, Animal
# ---------------------------------------------------------------------------
def toHtmlCalorieCropTargets(model: "LaModel") -> str:
    myCalMap = getattr(model.mDietLabels, "mCropCalorieKcalMap", None) or {}
    myTotal  = sum(myCalMap.values()) if myCalMap else 0.0

    myRows: List[List[str]] = []
    for myCropGuid, myKcal in myCalMap.items():
        myCrop = LaUtils.getCrop(myCropGuid)
        myName = myCrop.name if myCrop and myCrop.name else "Unknown"
        myPct  = (myKcal / myTotal * 100.0) if myTotal > 0 else 0.0
        myRows.append([myName, _fmtNum(myKcal, 0), f"{myPct:.1f}%"])

    myFooter = ["Total", _fmtNum(myTotal, 0), "100.0%"] if myRows else None
    myHtml  = _sectionTitle("Crop Calorie Targets")
    myHtml += _styledTable(
        theHeaders=["Crop", "Calories (kcal)", "% of Crop Total"],
        theRows=myRows or [["No crop calorie targets calculated", "", ""]],
        theFooter=myFooter,
    )
    return myHtml


def toHtmlCalorieAnimalTargets(model: "LaModel") -> str:
    myCalMap = getattr(model.mDietLabels, "mAnimalCalorieKcalMap", None) or {}
    myTotal  = sum(myCalMap.values()) if myCalMap else 0.0

    myRows: List[List[str]] = []
    for myAnimalGuid, myKcal in myCalMap.items():
        myAnimal = LaUtils.getAnimal(myAnimalGuid)
        myName   = myAnimal.name if myAnimal and myAnimal.name else "Unknown"
        myPct    = (myKcal / myTotal * 100.0) if myTotal > 0 else 0.0
        myRows.append([myName, _fmtNum(myKcal, 0), f"{myPct:.1f}%"])

    myFooter = ["Total", _fmtNum(myTotal, 0), "100.0%"] if myRows else None
    myHtml  = _sectionTitle("Animal Calorie Targets")
    myHtml += _styledTable(
        theHeaders=["Animal", "Calories (kcal)", "% of Animal Total"],
        theRows=myRows or [["No animal calorie targets calculated", "", ""]],
        theFooter=myFooter,
    )
    return myHtml


def toHtmlProductionCropTargets(model: "LaModel") -> str:
    myMap = getattr(model, "mProductionRequiredCropsMap", {}) or {}
    myRows: List[List[str]] = []
    myTotal = 0.0
    for myCropGuid, myKg in myMap.items():
        myCrop = LaUtils.getCrop(myCropGuid)
        myName = myCrop.name if myCrop else "Unknown"
        myRows.append([myName, _fmtNum(myKg, 0)])
        myTotal += float(myKg)

    myFooter = ["Total", _fmtNum(myTotal, 0)] if myRows else None
    myHtml  = _sectionTitle("Crop Production Targets")
    myHtml += _styledTable(
        theHeaders=["Crop", "Kilograms"],
        theRows=myRows or [["No crop production targets calculated", ""]],
        theFooter=myFooter,
    )
    return myHtml


def toHtmlProductionAnimalTargets(model: "LaModel") -> str:
    myMap = getattr(model, "mProductionRequiredAnimalsMap", {}) or {}
    myRows: List[List[str]] = []
    myTotal = 0.0
    for myAnimalGuid, myKg in myMap.items():
        myAnimal = LaUtils.getAnimal(myAnimalGuid)
        myName   = myAnimal.name if myAnimal else "Unknown"
        myRows.append([myName, _fmtNum(myKg, 0)])
        myTotal += float(myKg)

    myFooter = ["Total", _fmtNum(myTotal, 0)] if myRows else None
    myHtml  = _sectionTitle("Animal Production Targets")
    myHtml += _styledTable(
        theHeaders=["Animal", "Kilograms"],
        theRows=myRows or [["No animal production targets calculated", ""]],
        theFooter=myFooter,
    )
    return myHtml


def toHtmlAreaCropTargets(model: "LaModel") -> str:
    myMap = getattr(model, "mAreaTargetsCropsMap", {}) or {}
    myRows: List[List[str]] = []
    myTotal = 0.0
    for myCropGuid, myValue in myMap.items():
        if myCropGuid == "CommonTarget":
            continue
        myCrop = LaUtils.getCrop(myCropGuid)
        myName = myCrop.name if myCrop else "Unknown"
        myArea = float(myValue)
        myRows.append([myName, _fmtNum(myArea, 2)])
        myTotal += myArea

    myFooter = ["Total", _fmtNum(myTotal, 2)] if myRows else None
    myHtml  = _sectionTitle("Crop Area Targets")
    myHtml += _styledTable(
        theHeaders=["Crop", "Area (Ha)"],
        theRows=myRows or [["No crop area targets calculated", ""]],
        theFooter=myFooter,
    )
    return myHtml


def toHtmlAreaAnimalTargets(model: "LaModel") -> str:
    myMap = getattr(model, "mAreaTargetsAnimalsMap", {}) or {}
    myRows: List[List[str]] = []
    myTotal = 0.0
    for myAnimalGuid, myValue in myMap.items():
        if myAnimalGuid == "CommonTarget":
            continue
        myAnimal = LaUtils.getAnimal(myAnimalGuid)
        myName   = myAnimal.name if myAnimal else "Unknown"
        myArea   = float(myValue)
        myRows.append([myName, _fmtNum(myArea, 2)])
        myTotal += myArea

    myFooter = ["Total", _fmtNum(myTotal, 2)] if myRows else None
    myHtml  = _sectionTitle("Animal Area Targets")
    myHtml += _styledTable(
        theHeaders=["Animal", "Area (Ha)"],
        theRows=myRows or [["No animal area targets calculated", ""]],
        theFooter=myFooter,
    )
    return myHtml


# ---------------------------------------------------------------------------
# Chart panels — top-level functions called by the Run handler
# ---------------------------------------------------------------------------
def toHtmlMCalorieContributions(model: "LaModel") -> str:
    """Horizontal bar chart: Domestic Meat / Dairy / Wild Meat / Crops / Wild Plants."""
    myDietLabels = getattr(model, "mDietLabels", None)
    if not myDietLabels:
        return ""

    myMeat       = _safeAttr(myDietLabels, "animalMCalories", 0.0)
    myDairy      = _safeAttr(myDietLabels, "dairyMCalories", 0.0)
    myWildMeat   = _safeAttr(myDietLabels, "wildAnimalMCalories", 0.0)
    myCrops      = _safeAttr(myDietLabels, "cropMCalories", 0.0)
    myWildPlants = _safeAttr(myDietLabels, "wildPlantsMCalories", 0.0)

    myItems = [
        ("Domestic Meat", myMeat,       _PALETTE_BREAKDOWN[0]),
        ("Dairy",         myDairy,      _PALETTE_BREAKDOWN[2]),
        ("Wild Meat",     myWildMeat,   _PALETTE_BREAKDOWN[1]),
        ("Crops",         myCrops,      _PALETTE_BREAKDOWN[4]),
        ("Wild Plants",   myWildPlants, _PALETTE_BREAKDOWN[3]),
    ]

    myHtml  = _sectionTitle("MCalorie Contributions to the Overall Diet")
    myHtml += '<div style="padding:10px;">'
    myHtml += _chartHorizontalBars(myItems, theValueFmt="{:,.0f} MCals")
    myHtml += '</div>'
    return myHtml


def toHtmlHectaresLand(model: "LaModel") -> str:
    """Two vertical stacked bars: Hectares Grazing Land + Hectares Crop Land."""
    myAnimalAreaMap = getattr(model, "mAreaTargetsAnimalsMap", {}) or {}
    myCropAreaMap   = getattr(model, "mAreaTargetsCropsMap", {}) or {}

    myAnimalStacks: List[Tuple[str, float, str]] = []
    for myIndex, (myGuid, myValue) in enumerate(myAnimalAreaMap.items()):
        if myGuid == "CommonTarget":
            continue
        myAnimal = LaUtils.getAnimal(myGuid)
        myName   = myAnimal.name if myAnimal else "Unknown"
        myColor  = _PALETTE_ANIMALS[myIndex % len(_PALETTE_ANIMALS)]
        myAnimalStacks.append((myName, float(myValue), myColor))

    myCropStacks: List[Tuple[str, float, str]] = []
    for myIndex, (myGuid, myValue) in enumerate(myCropAreaMap.items()):
        if myGuid == "CommonTarget":
            continue
        myCrop  = LaUtils.getCrop(myGuid)
        myName  = myCrop.name if myCrop else "Unknown"
        myColor = _PALETTE_CROPS[myIndex % len(_PALETTE_CROPS)]
        myCropStacks.append((myName, float(myValue), myColor))

    myAnimalSvg = _chartStackedVerticalBar(
        myAnimalStacks, theUnitLabel="Hectares"
    )
    myCropSvg = _chartStackedVerticalBar(
        myCropStacks, theUnitLabel="Hectares"
    )

    myHtml  = _sectionTitle("Land Composition")
    myHtml += (
        '<table width="100%" cellpadding="10" cellspacing="0" border="0">'
        '<tr>'
        f'<td align="center" valign="top" width="50%">'
        f'<div style="font-weight:bold; margin-bottom:6px;">Hectares Grazing Land</div>'
        f'{myAnimalSvg}</td>'
        f'<td align="center" valign="top" width="50%">'
        f'<div style="font-weight:bold; margin-bottom:6px;">Hectares Crop Land</div>'
        f'{myCropSvg}</td>'
        '</tr></table>'
    )
    return myHtml


def toHtmlHerdCharts(model: "LaModel") -> str:
    """Two grouped bar charts: Animals per Hectare + Herd Sizes."""
    myHerdMap = getattr(model, "mAnimalHerdMap", {}) or {}
    myAreaMap = getattr(model, "mAreaTargetsAnimalsMap", {}) or {}

    if not myHerdMap:
        myHtml  = _sectionTitle("Herd Characteristics")
        myHtml += (
            f'<p style="color:{_MUTED}; font-style:italic; padding:10px;">'
            'Herd dynamics are only computed in Animals First / Dairy Separate '
            'mode. Switch to that mode to see Animals-per-Hectare and Herd-Size '
            'charts.</p>'
        )
        return myHtml

    myGuids       = list(myHerdMap.keys())
    myLabels      = [LaUtils.getAnimal(g).name if LaUtils.getAnimal(g) else "Unknown" for g in myGuids]
    myAdults      = [myHerdMap[g].get("adults",    0.0) for g in myGuids]
    myOffspring   = [myHerdMap[g].get("offspring", 0.0) for g in myGuids]
    myDensityAdults    = [(a / float(myAreaMap.get(g, 0)) if myAreaMap.get(g, 0) else 0.0)
                          for a, g in zip(myAdults, myGuids)]
    myDensityOffspring = [(o / float(myAreaMap.get(g, 0)) if myAreaMap.get(g, 0) else 0.0)
                          for o, g in zip(myOffspring, myGuids)]

    myAdultColor     = "#3F51B5"
    myOffspringColor = "#FF9800"

    myHerdSizesSvg = _chartGroupedBars(
        myLabels,
        [
            ("Adults",    myAdults,    myAdultColor),
            ("Offspring", myOffspring, myOffspringColor),
        ],
        theValueFmt="{:,.0f}",
    )
    myDensitySvg = _chartGroupedBars(
        myLabels,
        [
            ("Adults",    myDensityAdults,    myAdultColor),
            ("Offspring", myDensityOffspring, myOffspringColor),
        ],
        theValueFmt="{:,.1f}",
    )

    myHtml  = _sectionTitle("Herd Characteristics")
    myHtml += (
        '<table width="100%" cellpadding="10" cellspacing="0" border="0">'
        '<tr>'
        f'<td align="center" valign="top" width="50%">'
        f'<div style="font-weight:bold; margin-bottom:6px;">Herd Sizes</div>'
        f'{myHerdSizesSvg}</td>'
        f'<td align="center" valign="top" width="50%">'
        f'<div style="font-weight:bold; margin-bottom:6px;">Animals per Hectare</div>'
        f'{myDensitySvg}</td>'
        '</tr></table>'
    )
    return myHtml


# ---------------------------------------------------------------------------
# 12-Month Seasonal Calendar (Thesis Fig. 5.11) + Agronomy & Wool Reports
# ---------------------------------------------------------------------------
def _chartRadialSeasonalCalendar(theCalendar) -> str:
    """Radial 12-month agro-pastoral calendar inspired by Thesis Figure 5.11."""
    import math
    from matplotlib.figure import Figure
    from matplotlib.patches import Patch

    myMonths = getattr(theCalendar, "mMonths", None) or []
    if len(myMonths) != 12:
        return f'<div style="color:{_MUTED}; font-style:italic;">No seasonal data.</div>'

    myFig = Figure(figsize=(5.4, 5.4), facecolor="white", dpi=100)
    myAx = myFig.add_subplot(111, projection="polar")
    myAx.set_theta_zero_location("N")
    myAx.set_theta_direction(-1)

    myStep = 2.0 * math.pi / 12.0
    myAngles = [i * myStep for i in range(12)]
    myWidth = myStep * 0.94

    # Concentric ring bands (outer -> inner):
    #   Ring 3 (r=3.1..3.9): Crop Timeline (Sowing, Maintenance, Harvest, Stubble)
    #   Ring 2 (r=2.1..2.9): Herd Lifecycle (Birthing, Weaning, Lactating, Gestating)
    #   Ring 1 (r=1.1..1.9): Dairy Availability (Increasing, Full, Decreasing)
    #   Inner curve (r=0.2..1.0): Normalized Monthly Pasture Bottleneck Pressure
    myCropColors = []
    myHerdColors = []
    myDairyColors = []
    for myM in myMonths:
        myCP = set(myM.mCropPhases)
        if "Harvest" in myCP:
            myCropColors.append("#E65100")       # harvest orange
        elif "Sowing" in myCP:
            myCropColors.append("#8D6E63")       # sowing brown
        elif "Stubble Grazing" in myCP:
            myCropColors.append("#FBC02D")       # stubble gold
        elif "Flowering" in myCP:
            myCropColors.append("#66BB6A")       # spring flowering green
        else:
            myCropColors.append("#A5D6A7")       # growing / maintenance light green

        myHP = set(myM.mHerdPhases)
        if "Birthing" in myHP:
            myHerdColors.append("#EC407A")       # birthing rose
        elif "Weaning" in myHP:
            myHerdColors.append("#AB47BC")       # weaning purple
        elif "Breeding" in myHP:
            myHerdColors.append("#FF7043")       # breeding coral
        elif "Lactating" in myHP:
            myHerdColors.append("#42A5F5")       # lactating blue
        else:
            myHerdColors.append("#78909C")       # gestating slate

        if "Full Dairy" in myHP:
            myDairyColors.append("#1E88E5")      # full dairy deep blue
        elif "Increasing Dairy" in myHP:
            myDairyColors.append("#90CAF9")      # rising dairy sky blue
        elif "Decreasing Dairy" in myHP:
            myDairyColors.append("#64B5F6")      # tapering dairy
        else:
            myDairyColors.append("#ECEFF1")      # dry / no surplus dairy

    myCenters = [a + myStep * 0.5 for a in myAngles]
    myAx.bar(myCenters, [0.80] * 12, width=myWidth, bottom=3.10, color=myCropColors, edgecolor="white", linewidth=1.0)
    myAx.bar(myCenters, [0.80] * 12, width=myWidth, bottom=2.10, color=myHerdColors, edgecolor="white", linewidth=1.0)
    myAx.bar(myCenters, [0.75] * 12, width=myWidth, bottom=1.15, color=myDairyColors, edgecolor="white", linewidth=1.0)

    # Inner radial polygon of monthly effective pasture hectares needed (bottleneck radar)
    myPastureHa = [float(m.mEffectivePastureHaNeeded) for m in myMonths]
    myMaxHa = max(myPastureHa) if max(myPastureHa) > 0.0 else 1.0
    myRadii = [0.20 + 0.85 * (h / myMaxHa) for h in myPastureHa]
    myPolyAngles = myCenters + [myCenters[0]]
    myPolyRadii = myRadii + [myRadii[0]]
    myAx.plot(myPolyAngles, myPolyRadii, color="#C62828", linewidth=2.0)
    myAx.fill(myPolyAngles, myPolyRadii, color="#EF5350", alpha=0.25)

    # Mark peak bottleneck month
    myPeakIdx = int(getattr(theCalendar, "mBottleneckMonthIndex", 0) or 0)
    if 0 <= myPeakIdx < 12 and max(myPastureHa) > 0.0:
        myAx.scatter([myCenters[myPeakIdx]], [myRadii[myPeakIdx]], color="#B71C1C", s=45, zorder=5)

    myAx.set_xticks(myCenters)
    myAx.set_xticklabels([m.mMonthName for m in myMonths], fontsize=9, fontweight="bold")
    myAx.set_yticks([])
    myAx.set_ylim(0.0, 4.15)
    myAx.spines["polar"].set_color("#CFD8DC")

    myLegendItems = [
        Patch(facecolor="#8D6E63", label="Crop: Sowing"),
        Patch(facecolor="#66BB6A", label="Crop: Growing/Flowering"),
        Patch(facecolor="#E65100", label="Crop: Harvest"),
        Patch(facecolor="#FBC02D", label="Crop: Stubble Open"),
        Patch(facecolor="#EC407A", label="Herd: Birthing"),
        Patch(facecolor="#42A5F5", label="Herd: Lactating"),
        Patch(facecolor="#1E88E5", label="Dairy: Full (May–Jul)"),
        Patch(facecolor="#EF5350", label="Inner: Pasture Pressure"),
    ]
    myAx.legend(
        handles=myLegendItems,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.06),
        ncol=2,
        fontsize=7.5,
        frameon=False,
    )
    myAx.set_title("12-Month Agro-Pastoral Timeline (Thesis Fig. 5.11)", fontsize=10, fontweight="bold", pad=12)
    myFig.tight_layout()
    return _figureToImgTag(myFig, theMaxWidthCss="100%")


def _chartMonthlyFeedBalance(theCalendar) -> str:
    """Stacked bar of monthly forage sources + secondary-axis bottleneck pasture ha."""
    from matplotlib.figure import Figure

    myMonths = getattr(theCalendar, "mMonths", None) or []
    if len(myMonths) != 12:
        return f'<div style="color:{_MUTED}; font-style:italic;">No seasonal data.</div>'

    myX = list(range(12))
    myLabels = [m.mMonthName for m in myMonths]
    myFallow = [float(m.mFallowStubbleSupplyMCal) for m in myMonths]
    myFodder = [float(m.mFodderSupplyMCal) for m in myMonths]
    myPasture = [float(m.mNaturalPastureNeededMCal) for m in myMonths]
    myEffHa = [float(m.mEffectivePastureHaNeeded) for m in myMonths]

    myFig = Figure(figsize=(6.4, 4.3), facecolor="white", dpi=100)
    myAx = myFig.add_subplot(111)

    myBottomFodder = myFallow
    myBottomPasture = [a + b for a, b in zip(myFallow, myFodder)]

    myAx.bar(myX, myFallow, color="#FBC02D", label="Fallow & Stubble (MCal)")
    myAx.bar(myX, myFodder, bottom=myBottomFodder, color="#8D6E63", label="Supplemental Fodder (MCal)")
    myAx.bar(myX, myPasture, bottom=myBottomPasture, color="#66BB6A", label="Natural Pasture (MCal)")
    myAx.set_xticks(myX)
    myAx.set_xticklabels(myLabels, fontsize=8.5)
    myAx.set_ylabel("Monthly Herd Feed (MCal)", fontsize=8.5, color="#333333")
    myAx.grid(axis="y", linestyle=":", alpha=0.5)
    myAx.spines["top"].set_visible(False)

    myAx2 = myAx.twinx()
    myAx2.plot(myX, myEffHa, color="#C62828", marker="o", linewidth=2.0, markersize=4.5, label="Seasonal Pasture Ha Needed")
    myAx2.set_ylabel("Effective Pasture Area (ha)", fontsize=8.5, color="#C62828")
    myAx2.tick_params(axis="y", labelcolor="#C62828", labelsize=8)
    myAx2.spines["top"].set_visible(False)

    myPeakIdx = int(getattr(theCalendar, "mBottleneckMonthIndex", 0) or 0)
    if 0 <= myPeakIdx < 12 and myEffHa[myPeakIdx] > 0.0:
        myAx2.annotate(
            f"Peak: {myLabels[myPeakIdx]} ({myEffHa[myPeakIdx]:,.0f} ha)",
            xy=(myPeakIdx, myEffHa[myPeakIdx]),
            xytext=(0, 8),
            textcoords="offset points",
            ha="center",
            fontsize=8,
            fontweight="bold",
            color="#B71C1C",
        )

    myH1, myL1 = myAx.get_legend_handles_labels()
    myH2, myL2 = myAx2.get_legend_handles_labels()
    myAx.legend(myH1 + myH2, myL1 + myL2, loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=2, fontsize=7.5, frameon=False)
    myAx.set_title("Monthly Livestock Feed Balance & Seasonal Bottleneck", fontsize=10, fontweight="bold", pad=10)
    myFig.tight_layout()
    return _figureToImgTag(myFig, theMaxWidthCss="100%")


def toHtmlSeasonalCalendar(model: "LaModel", theIncludeCharts: bool = True) -> str:
    """12-Month Seasonal Calendar (Thesis Fig. 5.11) section: charts + bottleneck table."""
    myCal = getattr(model, "mSeasonalCalendar", None)
    if myCal is None or not getattr(myCal, "mMonths", None):
        myHtml = _sectionTitle("12-Month Seasonal Calendar (Thesis Fig. 5.11)")
        myHtml += (
            f'<p style="color:{_MUTED}; font-style:italic; padding:8px;">'
            'Run a calculation to compute the 12-month agro-pastoral timeline and seasonal feed bottlenecks.</p>'
        )
        return myHtml

    myHtml = _sectionTitle("12-Month Seasonal Calendar & Feed Bottlenecks (Thesis Fig. 5.11)")
    myHtml += (
        f'<p style="margin:6px 4px 10px 4px; font-size:9.5pt; color:#333;">'
        f'{myCal.mSummaryNote}</p>'
    )

    myKpiRows = [
        ["Peak Bottleneck Month", f"<b>{myCal.mBottleneckMonth}</b> ({myCal.mBottleneckPastureHa:,.1f} effective ha vs. {myCal.mSteadyStatePastureHa:,.1f} ha annual mean · {myCal.mPeakToSteadyStateRatio:.2f}×)"],
        ["Stubble–Lactation Overlap (Jun–Sep)", f"<b>{myCal.mStubbleLactationOverlapPct:.1f}%</b> of lactating-herd feed demand coincides with post-harvest stubble access"],
        ["Peak Dairy Availability", f"<b>{myCal.mPeakDairyMonth}</b> ({myCal.mPeakDairyMCal:,.1f} MCal/mo; annual total {myCal.mAnnualDairyMCal:,.1f} MCal)"],
        ["Annual Forage Partition", f"Demand {myCal.mAnnualDemandMCal:,.1f} MCal = Fallow/Stubble {myCal.mAnnualFallowSupplyMCal:,.1f} + Fodder {myCal.mAnnualFodderSupplyMCal:,.1f} + Natural Pasture {myCal.mAnnualPastureMCal:,.1f} MCal"],
    ]
    myHtml += _styledTable(
        ["Seasonal Diagnostic", "Value"],
        myKpiRows,
        ["left", "left"],
    )

    if theIncludeCharts:
        myRadialImg = _chartRadialSeasonalCalendar(myCal)
        myBalanceImg = _chartMonthlyFeedBalance(myCal)
        myHtml += (
            '<table width="100%" cellpadding="8" cellspacing="0" border="0" style="margin-top:8px;">'
            '<tr>'
            f'<td align="center" valign="top" width="48%">{myRadialImg}</td>'
            f'<td align="center" valign="top" width="52%">{myBalanceImg}</td>'
            '</tr></table>'
        )

    myRows = []
    for myM in myCal.mMonths:
        myIsPeak = (myM.mMonthIndex == myCal.mBottleneckMonthIndex and myM.mEffectivePastureHaNeeded > 0.0)
        myMonthLabel = f"<b>{myM.mMonthName} ★</b>" if myIsPeak else myM.mMonthName
        myRows.append([
            myMonthLabel,
            ", ".join(myM.mCropPhases[:2]) or "—",
            f"{myM.mTotalDemandMCal:,.1f}",
            f"{myM.mFallowStubbleSupplyMCal:,.1f}",
            f"{myM.mFodderSupplyMCal:,.1f}",
            f"{myM.mNaturalPastureNeededMCal:,.1f}",
            f"{myM.mPastureProductivityIndex:.2f}×",
            f"<b>{myM.mEffectivePastureHaNeeded:,.1f}</b>" if myIsPeak else f"{myM.mEffectivePastureHaNeeded:,.1f}",
            f"{myM.mDairyAvailableMCal:,.1f}",
        ])
    myHtml += _styledTable(
        [
            "Month", "Crop Phase", "Demand (MCal)", "Fallow/Stubble",
            "Fodder", "Pasture (MCal)", "Pasture Index", "Eff. Pasture (ha)", "Dairy (MCal)",
        ],
        myRows,
        ["left", "left", "right", "right", "right", "right", "right", "right", "right"],
    )
    return myHtml


def toHtmlAgronomyAndWool(model: "LaModel") -> str:
    """Legume soil-fertility rotation (§ 5.5) and Wool/fibre production (§ 4.2.4) tables."""
    myHtml = ""
    mySoil = getattr(model, "mSoilFertility", None)
    if mySoil is not None:
        myHtml += _sectionTitle("Legume Nitrogen Fixation & Soil-Fertility Rotation (Thesis § 5.5)", _GREEN_HEADER_BG)
        myFeedbackLabel = (
            f"Active (cereal fallow multiplier = {mySoil.mEffectiveCerealFallowFactor:.2f}×)"
            if mySoil.mFeedbackEnabled
            else "Diagnostic only (enable in Advanced panel to adjust cereal fallow)"
        )
        mySoilRows = [
            ["Soil Nitrogen Status", f"<b>{mySoil.mRiskLevel}</b>"],
            ["Rotation Feedback Mode", myFeedbackLabel],
            ["Annual Sown Cropland", f"{mySoil.mAnnualCropSownHa:,.2f} ha (Legumes: {mySoil.mLegumeSownHa:,.2f} ha [{mySoil.mLegumeSharePct:.1f}%] · Cereals: {mySoil.mCerealSownHa:,.2f} ha [{mySoil.mCerealSharePct:.1f}%])"],
            ["Perennial Crops & Total Fallow", f"Perennials: {mySoil.mPerennialSownHa:,.2f} ha · Rested Fallow: {mySoil.mTotalFallowHa:,.2f} ha"],
            ["Estimated Biological N Fixed (Legumes)", f"+{mySoil.mEstimatedNitrogenFixedKg:,.0f} kg N/yr"],
            ["Fallow Mineralisation Credit", f"+{mySoil.mEstimatedFallowNitrogenCreditKg:,.0f} kg N/yr"],
            ["Estimated Cereal N Export", f"-{mySoil.mEstimatedCerealNitrogenExportKg:,.0f} kg N/yr"],
            ["Net Settlement N Balance", f"<b>{mySoil.mNitrogenBalanceKg:+,.0f} kg N/yr</b> ({mySoil.mNitrogenBalanceKgPerCerealHa:+.1f} kg N per cereal ha)"],
        ]
        myHtml += _styledTable(["Agronomic Metric", "Value"], mySoilRows, ["left", "left"])
        if mySoil.mSummaryNote:
            myHtml += f'<p style="margin:4px 4px 10px 4px; font-size:9.2pt; color:#333;">{mySoil.mSummaryNote}</p>'

    myWool = getattr(model, "mWoolResult", None)
    if myWool is not None:
        myHtml += _sectionTitle("Wool / Fibre Production & Wether-Flock Trade-Off (Thesis § 4.2.4)", _ORANGE_HEADER_BG)
        myWoolSummaryRows = [
            ["Textile Sufficiency", f"<b>{myWool.mTextileSufficiencyStatus}</b>"],
            ["Byproduct Wool (Breeding Adults)", f"{myWool.mTotalByproductWoolKg:,.1f} kg/yr ({myWool.mByproductWoolKgPerPerson:.2f} kg/person/yr)"],
            ["Wool Target Setting", f"{myWool.mTargetWoolKgPerPerson:.2f} kg/person/yr ({myWool.mTargetWoolTotalKg:,.1f} kg/yr total)" if myWool.mTargetWoolKgPerPerson > 0 else "0.00 kg/person/yr (byproduct accounting only)"],
            ["Dedicated Wool Wethers Added", f"{myWool.mTotalDedicatedWethers:,.1f} head (+{myWool.mTotalWetherWoolKg:,.1f} kg/yr wool · +{myWool.mTotalExtraFeedMCal:,.1f} MCal · +{myWool.mTotalExtraGrazingHa:,.2f} ha pasture)"],
            ["Total Annual Wool Output", f"<b>{myWool.mTotalWoolKg:,.1f} kg/yr</b> ({myWool.mTotalWoolKgPerPerson:.2f} kg/person/yr)"],
        ]
        myHtml += _styledTable(["Wool / Fibre Metric", "Value"], myWoolSummaryRows, ["left", "left"])

        mySpeciesRows = []
        for myItem in myWool.mByAnimal.values():
            mySpeciesRows.append([
                myItem.mAnimalName,
                "Yes" if myItem.mProducesFleece else "No",
                f"{myItem.mFleeceWeightKgPerHead:.2f}",
                f"{myItem.mBreedingAdults:,.1f}",
                f"{myItem.mByproductWoolKg:,.1f}",
                f"{myItem.mDedicatedWethers:,.1f}",
                f"{myItem.mTotalWoolKg:,.1f}",
                f"{myItem.mExtraGrazingHa:,.2f}",
            ])
        if mySpeciesRows:
            myHtml += _styledTable(
                ["Species", "Fleece?", "kg/head/yr", "Adults", "Byproduct (kg)", "Wethers", "Total Wool (kg)", "Extra Pasture (ha)"],
                mySpeciesRows,
                ["left", "center", "right", "right", "right", "right", "right", "right"],
            )
        for myWarn in myWool.mWarnings:
            myHtml += f'<p style="margin:4px 4px 6px 4px; font-size:9pt; color:#B71C1C;"><b>Note:</b> {myWarn}</p>'

    myHtml += toHtmlFallowManuring(model, theIncludeCharts=True)
    return myHtml


def _chartSeasonalManureAndCompaction(theManuring) -> str:
    """Monthly livestock N fate (retained vs volatilized vs off-site) and weed/compaction curves."""
    from matplotlib.figure import Figure

    myMonths = getattr(theManuring, "mMonths", None) or []
    if len(myMonths) != 12:
        return f'<div style="color:{_MUTED}; font-style:italic;">No manuring data.</div>'

    myX = list(range(12))
    myLabels = [m.mMonthName for m in myMonths]
    myRetained = [float(m.mRetainedFieldNKg) for m in myMonths]
    myVolatilized = [float(m.mVolatilizedNKg) for m in myMonths]
    myOffsite = [float(m.mOffsiteLostNKg) for m in myMonths]
    myBottomOffsite = [r + v for r, v in zip(myRetained, myVolatilized)]
    myWeedPct = [float(m.mWeedSuppressionIndex) * 100.0 for m in myMonths]
    myCompPct = [float(m.mWetCompactionRisk) * 100.0 for m in myMonths]

    myFig = Figure(figsize=(6.8, 3.6), facecolor="white", dpi=100)
    myAx = myFig.add_subplot(111)
    myAx.bar(myX, myRetained, width=0.58, color="#2E7D32", alpha=0.88, label="Retained field N (kg)")
    myAx.bar(myX, myVolatilized, bottom=myRetained, width=0.58, color="#FB8C00", alpha=0.80, label="NH3 volatilized (kg)")
    myAx.bar(myX, myOffsite, bottom=myBottomOffsite, width=0.58, color="#90A4AE", alpha=0.75, label="Transhumance off-site (kg)")
    myAx.set_xticks(myX)
    myAx.set_xticklabels(myLabels, fontsize=8.5)
    myAx.set_ylabel("Monthly Livestock N Fate (kg N)", fontsize=9, color="#2E4053")
    myAx.grid(axis="y", alpha=0.25, linestyle=":")

    myAx2 = myAx.twinx()
    myAx2.plot(myX, myWeedPct, color="#1565C0", marker="s", markersize=3.8, linewidth=1.8, label="Weed suppression (%)")
    myAx2.plot(myX, myCompPct, color="#C62828", marker="^", markersize=4.0, linewidth=1.8, linestyle="--", label="Wet compaction risk (%)")
    myAx2.set_ylim(0.0, 108.0)
    myAx2.set_ylabel("Weed / Compaction Index (%)", fontsize=9, color="#7B241C")

    myHandles1, myLabels1 = myAx.get_legend_handles_labels()
    myHandles2, myLabels2 = myAx2.get_legend_handles_labels()
    myAx.legend(
        myHandles1 + myHandles2,
        myLabels1 + myLabels2,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.24),
        ncol=3,
        fontsize=7.5,
        frameon=False,
    )
    myFig.tight_layout()
    return _figureToImgTag(myFig)


def toHtmlFallowManuring(model: "LaModel", theIncludeCharts: bool = True) -> str:
    """Fallow grazing manuring, intentional confinement, dung diversion, and soil physics section."""
    myManuring = getattr(model, "mManuringResult", None)
    if myManuring is None:
        return ""

    myHtml = _sectionTitle(
        "Fallow Grazing Manuring, Confinement & Dung Diversion",
        _TEAL_HEADER_BG,
    )
    if myManuring.mSummaryNote:
        myHtml += (
            f'<p style="margin:4px 4px 8px 4px; font-size:9.3pt; color:#2C3E50;">'
            f"{myManuring.mSummaryNote}</p>"
        )

    mySoil = getattr(model, "mSoilFertility", None)
    myWithManureBal = (
        f"<b>{mySoil.mNitrogenBalanceWithManureKg:+,.0f} kg N/yr</b> (crop + legume + fallow + livestock)"
        if mySoil is not None
        else f"+{myManuring.mNetFieldManureNKg:,.0f} kg N/yr livestock N"
    )
    mySummaryRows = [
        ["Confinement / Folding Regime", f"<b>{myManuring.mConfinementLabel}</b>"],
        ["Dung Diversion (Fuel & Mudbrick Temper)", f"{myManuring.mDungDiversionPct:.0f}% collectable dung -> <b>{myManuring.mDivertedFuelTemperKg:,.0f} kg DM/yr</b> ({myManuring.mDivertedKgPerHousehold:,.0f} kg/hh/yr)"],
        ["Plant-Available Livestock N Delivered", f"<b>+{myManuring.mNetFieldManureNKg:,.0f} kg N/yr</b> ({myManuring.mDirectFallowFoldingNKg:,.0f} kg direct folding/grazing = {myManuring.mNetManureNKgPerFallowHa:.1f} kg N/fallow ha; {myManuring.mInnerHaloCartedNKg:,.0f} kg inner halo = {myManuring.mInnerHaloNKgPerHa:.1f} kg N/ha)"],
        ["Nitrogen Losses (Transhumance / NH3)", f"-{myManuring.mOffsiteTranshumanceLostNKg:,.0f} kg N/yr off-site transhumance · -{myManuring.mVolatilizedLostNKg:,.0f} kg N/yr volatilized"],
        ["Combined Settlement N Balance", myWithManureBal],
        ["Fallow Weed Suppression & Weeding Saved", f"{myManuring.mWeedSuppressionScore * 100:.0f}% suppression (~{myManuring.mEstimatedWeedingHoursSaved:,.0f} weeding hrs/yr saved)"],
        ["Wet-Soil Compaction vs. Pig Biological Tillage", f"<b>{myManuring.mCompactionRiskLevel}</b> risk ({myManuring.mSoilCompactionRisk * 100:.0f}%) · Pig tillage offset: {myManuring.mPigTillageOffset * 100:.0f}% · Physical yield mult: <b>{myManuring.mSoilPhysicalYieldMult:.3f}×</b>"],
    ]
    myHtml += _styledTable(
        ["Manuring & Confinement Metric", "Value"],
        mySummaryRows,
        theNumericFromColumn=1,
        theHeaderColor=_TEAL_HEADER_BG,
    )

    if theIncludeCharts and myManuring.mMonths:
        myHtml += (
            '<div align="center" style="margin:8px 0;">'
            + _chartSeasonalManureAndCompaction(myManuring)
            + "</div>"
        )

    if myManuring.mSpeciesBreakdown:
        mySpRows = []
        for mySp in myManuring.mSpeciesBreakdown:
            myCompStr = (
                f"{mySp.mCompactionEffect:+.2f} (rooting)"
                if mySp.mCompactionEffect < 0.0
                else f"{mySp.mCompactionEffect:+.2f}"
            )
            mySpRows.append([
                f"{mySp.mAnimalName} ({mySp.mSpeciesGroup})",
                f"{mySp.mHeadCount:,.0f}",
                f"{mySp.mGrossDungDmKg:,.0f}",
                f"{mySp.mDivertedFuelTemperKg:,.0f}",
                f"{mySp.mFieldAvailableNKg:,.0f}",
                f"{mySp.mVolatilizedNKg:,.0f}",
                f"{mySp.mOffsiteLostNKg:,.0f}",
                f"{mySp.mWeedContribution:.2f}",
                myCompStr,
            ])
        myHtml += _styledTable(
            [
                "Species", "Head", "Dry Dung (kg)", "Fuel/Temper (kg)",
                "Field N (kg)", "Volat. N (kg)", "Off-site N (kg)", "Weed Role", "Compaction",
            ],
            mySpRows,
            theNumericFromColumn=1,
            theHeaderColor=_TEAL_HEADER_BG,
        )
    return myHtml


def _chartCropVulnerabilityAndTranshumance(theAgentic) -> str:
    """Monthly annual/perennial vulnerability bars overlaid with transhumance pressure."""
    from matplotlib.figure import Figure

    myMonths = getattr(theAgentic, "mMonths", None) or []
    if len(myMonths) != 12:
        return f'<div style="color:{_MUTED}; font-style:italic;">No landscape & labor data.</div>'

    myX = list(range(12))
    myLabels = [m.mMonthName for m in myMonths]
    myAnnualPct = [float(m.mAnnualVulnerability) * 100.0 for m in myMonths]
    myPerennialPct = [float(m.mPerennialVulnerability) * 100.0 for m in myMonths]
    myPressurePct = [float(m.mTranshumancePressure) * 100.0 for m in myMonths]

    myFig = Figure(figsize=(6.8, 3.6), facecolor="white", dpi=100)
    myAx = myFig.add_subplot(111)

    for myIdx, myMonth in enumerate(myMonths):
        if myMonth.mTranshumancePressure >= 0.55:
            myAx.axvspan(myIdx - 0.45, myIdx + 0.45, color="#FFEBEE", alpha=0.75, zorder=0)

    myAx.bar(
        [x - 0.18 for x in myX],
        myAnnualPct,
        width=0.36,
        color="#E65100",
        alpha=0.80,
        label="Annual crop vulnerability (%)",
        zorder=2,
    )
    myAx.bar(
        [x + 0.18 for x in myX],
        myPerennialPct,
        width=0.36,
        color="#2E6F73",
        alpha=0.72,
        label="Perennial browsing vulnerability (%)",
        zorder=2,
    )
    myAx.plot(
        myX,
        myPressurePct,
        color="#B71C1C",
        marker="o",
        linewidth=2.2,
        markersize=4.5,
        label="Transhumance pressure (%)",
        zorder=4,
    )
    myAx.axhline(
        55.0,
        color="#B71C1C",
        linestyle="--",
        linewidth=1.1,
        alpha=0.85,
        label="Transhumance threshold (55%)",
        zorder=3,
    )

    myAx.set_xticks(myX)
    myAx.set_xticklabels(myLabels, fontsize=8.5)
    myAx.set_ylim(0.0, 108.0)
    myAx.set_ylabel("Vulnerability / Pressure (%)", fontsize=8.5, color="#333333")
    myAx.grid(axis="y", linestyle=":", alpha=0.5)
    myAx.spines["top"].set_visible(False)
    myAx.spines["right"].set_visible(False)
    myAx.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.14),
        ncol=2,
        fontsize=7.5,
        frameon=False,
    )
    myAx.set_title(
        "Unfenced Crop Vulnerability & Monthly Transhumance Pressure",
        fontsize=10,
        fontweight="bold",
        pad=10,
    )
    myFig.tight_layout()
    return _figureToImgTag(myFig, theMaxWidthCss="100%")


def toHtmlAgenticLandscape(model: "LaModel", theIncludeCharts: bool = True) -> str:
    """Household, shepherd labor, unfenced crop-edge conflict, and transhumance HTML section."""
    myAgentic = getattr(model, "mAgenticLandscape", None)
    if myAgentic is None or not getattr(myAgentic, "mMonths", None):
        myHtml = _sectionTitle("Landscape, Tenure & Transhumance (No Barbed Wire)", _TEAL_HEADER_BG)
        myHtml += (
            f'<p style="color:{_MUTED}; font-style:italic; padding:8px;">'
            'Run a calculation to compute household/shepherd labor scaling, unfenced crop-edge conflict, '
            'and seasonal transhumance pressure.</p>'
        )
        return myHtml

    myHtml = _sectionTitle(
        "Household Labor, Unfenced Crop Conflict & Transhumance Pressure (Stage 1)",
        _TEAL_HEADER_BG,
    )
    myHtml += (
        f'<p style="margin:6px 4px 10px 4px; font-size:9.5pt; color:#333;">'
        f'{myAgentic.mSummaryNote}</p>'
    )

    # 1. Household, Parcel & Labor Summary
    mySummaryRows = [
        [
            "Households & Workforce",
            f"<b>{myAgentic.mHouseholds:,.1f} households</b> (at {myAgentic.mHouseholdSize:.1f} people/household) · "
            f"~{myAgentic.mWorkingAdults:,.1f} working adults",
        ],
        [
            "Arable Land per Household",
            f"{myAgentic.mSownHaPerHousehold:.2f} ha sown / {myAgentic.mTotalCropHaPerHousehold:.2f} ha total cropland per household",
        ],
        [
            "Manageable Field Parcels",
            f"<b>{myAgentic.mTotalParcelCount:,} parcels</b> (~{myAgentic.mTargetParcelHa:.2f} ha each; "
            f"{myAgentic.mAnnualParcelCount:,} annual + {myAgentic.mPerennialParcelCount:,} perennial; "
            f"{myAgentic.mParcelsPerHousehold:.1f} parcels/household)",
        ],
        [
            "Equivalent Arable Ring Radius",
            f"{myAgentic.mArableRingRadiusKm:.2f} km (cultivated zone around settlement)",
        ],
        [
            "Peak Pastoral Labor Demand",
            f"<b>{myAgentic.mTotalPeakPastoralLabor:,.1f} workers</b> "
            f"({myAgentic.mBaseHerdersRequired:,.1f} base herders + {myAgentic.mPeakVigilanceHerders:,.1f} peak crop-vigilance watchers; "
            f"{myAgentic.mPastoralLaborSharePct:.1f}% of working adults; "
            f"{myAgentic.mNonPastoralWorkingAdults:,.1f} adults free for tillage/crafts)",
        ],
        [
            "Emergent Herding Regime",
            f"<b>{myAgentic.mTranshumanceRegimeLabel}</b> "
            f"(peak conflict in {myAgentic.mPeakConflictMonth}: {myAgentic.mPeakConflictScore:.2f}; "
            + (
                f"transhumance months: {', '.join(myAgentic.mTranshumanceMonths)}"
                if myAgentic.mTranshumanceMonths
                else "no months >= 0.55 transhumance threshold"
            )
            + ")",
        ],
    ]
    myHtml += _styledTable(
        ["Household / Landscape Metric", "Value"],
        mySummaryRows,
        theNumericFromColumn=2,
        theHeaderColor=_TEAL_HEADER_BG,
    )

    # 2. Per-Species Herd Management Table
    if myAgentic.mSpeciesSummaries:
        mySpeciesRows = []
        for myS in myAgentic.mSpeciesSummaries:
            mySpeciesRows.append([
                f"{myS.mAnimalName} ({myS.mSpeciesClass})",
                f"{myS.mAdults:,.1f}",
                f"{myS.mTotalHead:,.1f}",
                f"{myS.mHeadPerHousehold:.2f}",
                f"{myS.mShepherdCapacity:.0f}",
                f"{myS.mBaseHerdersRequired:.1f}",
                f"{myS.mBrowsingRisk:.2f}×",
                f"{myS.mNaturalGrazingHa:,.1f}",
            ])
        myHtml += _sectionTitle("Per-Species Herd Management & Shepherd Scaling", _TEAL_HEADER_BG)
        myHtml += _styledTable(
            [
                "Species", "Adults", "Total Head", "Head / HH",
                "Head / Shepherd", "Base Herders", "Browsing Risk", "Nat. Grazing (ha)",
            ],
            mySpeciesRows,
            theNumericFromColumn=1,
            theHeaderColor=_TEAL_HEADER_BG,
        )

    # 3. Unfenced Crop-Edge ("No Barbed Wire") Regime Comparison Table
    if myAgentic.mRegimeComparison:
        myRegimeRows = []
        for myR in myAgentic.mRegimeComparison:
            myIsActive = myR.mRegimeKey == myAgentic.mFieldLayoutRegime
            myLabel = f"<b>{myR.mRegimeLabel} (Active)</b>" if myIsActive else myR.mRegimeLabel
            myRegimeRows.append([
                myLabel,
                f"{myR.mAnnualConflictPerimeterKm:,.1f}",
                f"{myR.mPerennialPerimeterKm:,.1f}",
                f"<b>{myR.mTotalConflictPerimeterKm:,.1f}</b>" if myIsActive else f"{myR.mTotalConflictPerimeterKm:,.1f}",
                f"{myR.mPeakVigilanceHerders:,.1f}",
                f"{myR.mRelativePerimeterPct:.1f}%",
            ])
        myHtml += _sectionTitle(
            'Unfenced Crop-Edge ("No Barbed Wire") Tenure Regime Comparison',
            _TEAL_HEADER_BG,
        )
        myHtml += _styledTable(
            [
                "Field Layout Regime", "Annual Edge (km)", "Perennial Edge (km)",
                "Total Interface (km)", "Vigilance Watchers", "% of Scattered",
            ],
            myRegimeRows,
            theNumericFromColumn=1,
            theHeaderColor=_TEAL_HEADER_BG,
        )

    # 4. 12-Month Crop Vulnerability & Transhumance Schedule
    myHtml += _sectionTitle("12-Month Crop Vulnerability & Transhumance Schedule", _TEAL_HEADER_BG)
    if theIncludeCharts:
        myImg = _chartCropVulnerabilityAndTranshumance(myAgentic)
        myHtml += f'<div style="text-align:center; margin:8px 0;">{myImg}</div>'

    myMonthRows = []
    for myM in myAgentic.mMonths:
        myIsTrans = myM.mTranshumancePressure >= 0.55
        myStrategyCell = (
            f"<b>{myM.mRecommendedStrategy}</b>"
            if myIsTrans or myM.mRecommendedStrategy == "Valley Floor / Stubble"
            else myM.mRecommendedStrategy
        )
        myMonthRows.append([
            f"<b>{myM.mMonthName}</b>" if myIsTrans else myM.mMonthName,
            f"{myM.mAnnualVulnerability * 100.0:.0f}%",
            f"{myM.mPerennialVulnerability * 100.0:.0f}%",
            f"{myM.mCombinedVulnerability * 100.0:.0f}%",
            f"{myM.mVigilanceHerdersNeeded:,.1f}",
            f"<b>{myM.mTranshumancePressure:.2f}</b>" if myIsTrans else f"{myM.mTranshumancePressure:.2f}",
            myStrategyCell,
        ])
    myHtml += _styledTable(
        [
            "Month", "Annual Vuln.", "Perennial Vuln.", "Weighted Vuln.",
            "Watchers Needed", "Transhumance Score", "Recommended Herd Location",
        ],
        myMonthRows,
        theNumericFromColumn=1,
        theHeaderColor=_TEAL_HEADER_BG,
    )
    return myHtml


# ---------------------------------------------------------------------------
# Full-report assembly — shared by the modal viewer and the PDF exporter
# ---------------------------------------------------------------------------
def buildFullReportHtml(model: "LaModel", theCalculationType: str = "") -> str:
    """Compose the complete thesis-style report HTML (tables + chart PNGs).

    Used by both the modal viewer (LaReportDialog) and the PDF exporter so
    they share the same source of truth. Includes basic styling and a
    wrapping <html>/<body> so it renders correctly through QTextBrowser
    and through QTextDocument.print_() to PDF.
    """
    return (
        "<html><head><meta charset='utf-8'><style>"
        "body { font-family: -apple-system, 'Helvetica Neue', Arial, sans-serif; "
        "       color: #222; }"
        "h1 { color: #3B5A8C; margin: 0 0 4px 0; }"
        "p.subtitle { color: #666; font-style: italic; margin: 0 0 12px 0; }"
        "</style></head><body>"
        "<h1>LanduseAnalyst Calculation Results</h1>"
        f"<p class='subtitle'>Calculation Method: {theCalculationType}</p>"
        + toHtml(model, theIncludeCharts=True)
        + toHtmlMCalorieContributions(model)
        + toHtmlCalorieCropTargets(model)
        + toHtmlCalorieAnimalTargets(model)
        + toHtmlProductionCropTargets(model)
        + toHtmlProductionAnimalTargets(model)
        + toHtmlAreaCropTargets(model)
        + toHtmlAreaAnimalTargets(model)
        + toHtmlHectaresLand(model)
        + toHtmlHerdCharts(model)
        + toHtmlSeasonalCalendar(model, theIncludeCharts=True)
        + toHtmlAgronomyAndWool(model)
        + toHtmlAgenticLandscape(model, theIncludeCharts=True)
        + "</body></html>"
    )


# ---------------------------------------------------------------------------
# JSON serialization (for export)
# ---------------------------------------------------------------------------
def toDict(model: "LaModel") -> Dict:
    """Serialize the model + computed results to a plain-dict for JSON export.

    Keys use human-readable animal/crop names (resolved via LaUtils) rather
    than GUIDs so the export file is meaningful to a person reading it.
    """
    myDietLabels = getattr(model, "mDietLabels", None)

    def _resolveAnimals(theMap):
        myResult = {}
        for myGuid, myValue in (theMap or {}).items():
            if myGuid == "CommonTarget":
                myResult["__commonTarget"] = myValue
                continue
            myAnimal = LaUtils.getAnimal(myGuid)
            myName = myAnimal.name if myAnimal else myGuid
            myResult[myName] = myValue
        return myResult

    def _resolveCrops(theMap):
        myResult = {}
        for myGuid, myValue in (theMap or {}).items():
            if myGuid == "CommonTarget":
                myResult["__commonTarget"] = myValue
                continue
            myCrop = LaUtils.getCrop(myGuid)
            myName = myCrop.name if myCrop else myGuid
            myResult[myName] = myValue
        return myResult

    return {
        "settings": {
            "name":                   getattr(model, "name", ""),
            "period":                 getattr(model, "period", ""),
            "population":             int(_safeAttr(model, "population", 0)),
            "caloriesPerPersonDaily": int(_safeAttr(model, "caloriesPerPersonDaily", 0)),
            "dietPercent":            _safeAttr(model, "dietPercent", 0),
            "meatPercent":            _safeAttr(model, "meatPercent", 0),
            "cropPercent":            _safeAttr(model, "cropPercent", 0),
            "dairyUtilisation":       _safeAttr(model, "dairyUtilisation", 0),
            "baseOnPlants":           bool(getattr(model, "baseOnPlants", False)),
            "includeDairy":           bool(getattr(model, "includeDairy", False)),
            "limitDairy":             bool(getattr(model, "limitDairy", False)),
            "limitDairyPercent":      _safeAttr(model, "limitDairyPercent", 100),
            "enableLegumeFertility":  bool(getattr(model, "mEnableLegumeFertility", False)),
            "woolTargetKgPerPerson":  float(getattr(model, "mWoolTargetKgPerPerson", 0.0) or 0.0),
            "householdSize":          float(getattr(model, "mHouseholdSize", 6.0) or 6.0),
            "fieldLayoutRegime":      str(getattr(model, "mFieldLayoutRegime", "scattered") or "scattered"),
            "targetParcelHa":         float(getattr(model, "mTargetParcelHa", 0.75) or 0.75),
            "confinementStrategy":    str(getattr(model, "mConfinementStrategy", "night_folding") or "night_folding"),
            "dungDiversionPct":       float(getattr(model, "mDungDiversionPct", 50.0) if getattr(model, "mDungDiversionPct", None) is not None else 50.0),
            "distanceGradedParcels":  bool(getattr(model, "mDistanceGradedParcels", False)),
        },
        "dietPortionPercent": {
            "plants":      _safeAttr(myDietLabels, "plantsPortionPct", 0),
            "animals":     _safeAttr(myDietLabels, "animalPortionPct", 0),
            "tameMeat":    _safeAttr(myDietLabels, "tameMeatPortionPct", 0),
            "wildMeat":    _safeAttr(myDietLabels, "wildAnimalPortionPct", 0),
            "dairy":       _safeAttr(myDietLabels, "dairyPortionPct", 0),
            "crops":       _safeAttr(myDietLabels, "cropsPortionPct", 0),
            "wildPlants":  _safeAttr(myDietLabels, "wildPlantsPortionPct", 0),
        },
        "mcalories": {
            "settlementAnnual": _safeAttr(myDietLabels, "megaCaloriesSettlementAnnual", 0),
            "perPersonAnnual":  _safeAttr(myDietLabels, "kiloCaloriesIndividualAnnual", 0),
            "crops":            _safeAttr(myDietLabels, "cropMCalories", 0),
            "animals":          _safeAttr(myDietLabels, "animalMCalories", 0),
            "dairy":            _safeAttr(myDietLabels, "dairyMCalories", 0),
            "wildMeat":         _safeAttr(myDietLabels, "wildAnimalMCalories", 0),
            "wildPlants":       _safeAttr(myDietLabels, "wildPlantsMCalories", 0),
            "dairySurplus":     _safeAttr(myDietLabels, "dairySurplusMCalories", 0),
        },
        "totalLandHa": _safeAttr(myDietLabels, "totalLandNeeded", 0),
        "crops": {
            "areaHa":     _resolveCrops(getattr(model, "mAreaTargetsCropsMap", {})),
            "productionKg": _resolveCrops(getattr(model, "mProductionRequiredCropsMap", {})),
            "calorieKcal":  _resolveCrops(getattr(myDietLabels, "mCropCalorieKcalMap", {})),
        },
        "animals": {
            "areaHa":     _resolveAnimals(getattr(model, "mAreaTargetsAnimalsMap", {})),
            "productionKg": _resolveAnimals(getattr(model, "mProductionRequiredAnimalsMap", {})),
            "calorieKcal":  _resolveAnimals(getattr(myDietLabels, "mAnimalCalorieKcalMap", {})),
            "herd":         _resolveAnimals(getattr(model, "mAnimalHerdMap", {})),
        },
        "soilFertility": (
            model.mSoilFertility.toDict()
            if getattr(model, "mSoilFertility", None) is not None
            else None
        ),
        "wool": (
            model.mWoolResult.toDict()
            if getattr(model, "mWoolResult", None) is not None
            else None
        ),
        "seasonalCalendar": (
            model.mSeasonalCalendar.toDict()
            if getattr(model, "mSeasonalCalendar", None) is not None
            else None
        ),
        "agenticLandscape": (
            model.mAgenticLandscape.toDict()
            if getattr(model, "mAgenticLandscape", None) is not None
            else None
        ),
        "fallowManuring": (
            model.mManuringResult.toDict()
            if getattr(model, "mManuringResult", None) is not None
            else None
        ),
    }


# ---------------------------------------------------------------------------
# Accessor helpers retained for compatibility
# ---------------------------------------------------------------------------
def getAreaTargetsAnimalsMap(model: "LaModel") -> Dict[str, float]:
    if hasattr(model, "mAreaTargetsAnimalsMap"):
        return model.mAreaTargetsAnimalsMap
    return {}


def getAreaTargetsCropsMap(model: "LaModel") -> Dict[str, float]:
    if hasattr(model, "mAreaTargetsCropsMap"):
        return model.mAreaTargetsCropsMap
    return {}
