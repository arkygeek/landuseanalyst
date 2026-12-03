"""
lalayerstyles.py — QGIS renderers for the layers Landuse Analyst produces.

All styling lives here so :mod:`la.gui.lacatchmenttask` and the main form
share one look: green catchment masks for crops, amber for grazing, a warm
semi-transparent walking-cost gradient, a red settlement marker and an
opt-in shaded-relief treatment for the DEM.
"""

import os
from typing import Optional

from qgis.PyQt.QtGui import QColor, QFont
from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsColorRampShader,
    QgsFillSymbol,
    QgsGraduatedSymbolRenderer,
    QgsHillshadeRenderer,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsPalettedRasterRenderer,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsRendererCategory,
    QgsRendererRange,
    QgsSimpleLineSymbolLayer,
    QgsSingleBandPseudoColorRenderer,
    QgsSingleSymbolRenderer,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)

_QML_MASK_STYLE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),  # la/
    "resources", "styles", "catchment_mask.qml",
)

# Mask fills: crop land vs grazing land.
_CROP_COLOUR    = QColor(46, 139, 87, 170)    # sea green
_FALLOW_COLOUR  = QColor(154, 205, 50, 150)   # yellow-green: rested cropland
_GRAZING_COLOUR = QColor(218, 165, 32, 170)   # goldenrod

# Walking-cost ramp (seconds): near → far. Warm tans keep the DEM legible.
_COST_RAMP = [
    (0.0,   QColor(255, 255, 229)),
    (0.25,  QColor(254, 227, 145)),
    (0.5,   QColor(254, 153, 41)),
    (0.75,  QColor(204, 76, 2)),
    (1.0,   QColor(102, 37, 6)),
]
_COST_OPACITY = 0.45

# Elevation ramp for the shaded-relief helper (metres, relative to layer range).
_DEM_RAMP = [
    (0.0,  QColor(38, 115, 0)),      # valley floor greens
    (0.25, QColor(139, 190, 60)),
    (0.5,  QColor(230, 220, 120)),
    (0.75, QColor(160, 110, 60)),
    (1.0,  QColor(255, 255, 255)),   # peaks
]


class LaLayerStyles:
    """Static helpers that apply the plugin's renderers to QGIS layers."""

    @staticmethod
    def applyCatchmentMaskStyle(theLayer: QgsRasterLayer, theIsCrop: bool = True, theCategory: str = "") -> None:
        """
        Style a ``{0,1}`` catchment mask: value 1 filled, 0 transparent.

        :param theLayer: Loaded mask raster layer.
        :param theIsCrop: True for crop land (green), False for grazing (amber).
        :param theCategory: ``"fallow"`` picks the lighter rested-cropland colour.
        """
        myColour = _CROP_COLOUR if theIsCrop else _GRAZING_COLOUR
        if theCategory == "fallow":
            myColour = _FALLOW_COLOUR
        elif theCategory == "preview":
            myColour = QColor(255, 140, 0, 150)   # orange: transient search preview
        myClasses = [
            QgsPalettedRasterRenderer.Class(1, myColour, "Catchment"),
        ]
        myRenderer = QgsPalettedRasterRenderer(theLayer.dataProvider(), 1, myClasses)
        theLayer.setRenderer(myRenderer)
        theLayer.triggerRepaint()

    @staticmethod
    def applyCostSurfaceStyle(theLayer: QgsRasterLayer) -> None:
        """
        Semi-transparent warm gradient over the walking-cost raster.

        :param theLayer: Loaded cost-surface raster layer (seconds).
        """
        myStats = theLayer.dataProvider().bandStatistics(1)
        myMin = float(myStats.minimumValue)
        myMax = float(myStats.maximumValue)
        if not myMax > myMin:
            myMax = myMin + 1.0
        LaLayerStyles._applyPseudoColour(theLayer, myMin, myMax, _COST_RAMP)
        theLayer.setOpacity(_COST_OPACITY)
        theLayer.triggerRepaint()

    @staticmethod
    def applySettlementStyle(theLayer: QgsVectorLayer) -> None:
        """
        Bright red circle with a black outline for the settlement seed.

        :param theLayer: Point memory layer holding the seed.
        """
        mySymbol = QgsMarkerSymbol.createSimple({
            "name": "circle",
            "color": "220,30,30,255",
            "outline_color": "0,0,0,255",
            "outline_width": "0.4",
            "size": "4.0",
        })
        theLayer.setRenderer(QgsSingleSymbolRenderer(mySymbol))
        theLayer.triggerRepaint()

    @staticmethod
    def applyShadedRelief(theDemLayer: QgsRasterLayer) -> Optional[QgsRasterLayer]:
        """
        Colour the DEM by elevation and overlay a multiply-blended hillshade.

        Adds a duplicate ``<name> hillshade`` layer directly above the DEM in
        the layer tree. Returns that hillshade layer (or None if the DEM has
        no tree node).

        :param theDemLayer: The elevation raster to style.
        """
        myStats = theDemLayer.dataProvider().bandStatistics(1)
        LaLayerStyles._applyPseudoColour(
            theDemLayer, float(myStats.minimumValue), float(myStats.maximumValue), _DEM_RAMP
        )
        theDemLayer.triggerRepaint()

        myProject = QgsProject.instance()
        myNode = myProject.layerTreeRoot().findLayer(theDemLayer.id())
        if myNode is None:
            return None
        myHillshade = QgsRasterLayer(theDemLayer.source(), f"{theDemLayer.name()} hillshade")
        if not myHillshade.isValid():
            return None
        myRenderer = QgsHillshadeRenderer(myHillshade.dataProvider(), 1, 315.0, 45.0)
        myRenderer.setMultiDirectional(True)
        myHillshade.setRenderer(myRenderer)
        myHillshade.setBlendMode(myHillshade.blendMode().__class__.CompositionMode_Multiply)
        myProject.addMapLayer(myHillshade, False)
        myParent = myNode.parent()
        myIndex = myParent.children().index(myNode)
        myParent.insertLayer(myIndex, myHillshade)
        myHillshade.triggerRepaint()
        return myHillshade

    # ------------------------------------------------------------------
    @staticmethod
    def _applyPseudoColour(theLayer: QgsRasterLayer, theMin: float, theMax: float, theRamp) -> None:
        myShaderFunction = QgsColorRampShader()
        myShaderFunction.setColorRampType(QgsColorRampShader.Interpolated)
        myItems = []
        for myFraction, myColour in theRamp:
            myValue = theMin + myFraction * (theMax - theMin)
            myItems.append(QgsColorRampShader.ColorRampItem(myValue, myColour, f"{myValue:.0f}"))
        myShaderFunction.setColorRampItemList(myItems)
        myShader = QgsRasterShader()
        myShader.setRasterShaderFunction(myShaderFunction)
        myRenderer = QgsSingleBandPseudoColorRenderer(theLayer.dataProvider(), 1, myShader)
        myRenderer.setClassificationMin(theMin)
        myRenderer.setClassificationMax(theMax)
        theLayer.setRenderer(myRenderer)

    # ------------------------------------------------------------------
    # Stage 2-4 Agentic Landscape styling helpers
    # ------------------------------------------------------------------
    @staticmethod
    def applyPatchworkParcelsStyle(theLayer: QgsVectorLayer, theMode: str = "state") -> bool:
        """
        Apply a categorized or graduated polygon renderer to a parcel layer.

        :param theLayer: Polygon parcel layer (Stage 2 or Stage 4).
        :param theMode: One of ``"state"``, ``"soil_n"``, ``"exposed_edge"``, or ``"tenure_tier"``.
        :return: True if the layer has the required field and was styled, else False.
        """
        if theLayer is None or not theLayer.isValid():
            return False
        myFieldNames = set(theLayer.fields().names())
        myDefaultOutline = "70,60,45,190"

        if theMode == "state":
            if "state" not in myFieldNames:
                return False
            mySpecs = [
                ("sown", "76,175,80,195", myDefaultOutline, "Sown cropland"),
                ("fallow", "230,213,172,185", myDefaultOutline, "Rested fallow"),
                ("perennial", "85,107,47,210", myDefaultOutline, "Perennial (olives / grapes)"),
                ("unclaimed", "215,215,210,75", "130,130,125,110", "Unclaimed arable"),
            ]
            myCategories = []
            for myVal, myFill, myOutline, myLabel in mySpecs:
                mySymbol = QgsFillSymbol.createSimple({
                    "color": myFill,
                    "outline_color": myOutline,
                    "outline_width": "0.2",
                })
                myCategories.append(QgsRendererCategory(myVal, mySymbol, myLabel))
            myFallback = QgsFillSymbol.createSimple({
                "color": "200,200,200,90",
                "outline_color": myDefaultOutline,
                "outline_width": "0.2",
            })
            myCategories.append(QgsRendererCategory("", myFallback, "Other"))
            myRenderer = QgsCategorizedSymbolRenderer("state", myCategories)

        elif theMode == "soil_n":
            if "soil_n_kg_ha" not in myFieldNames:
                return False
            myRangesSpec = [
                (0.0, 25.0, "#A1887F", "Depleted (<25 kg/ha)"),
                (25.0, 45.0, "#FFB74D", "Low (25-45 kg/ha)"),
                (45.0, 65.0, "#DCE775", "Moderate (45-65 kg/ha)"),
                (65.0, 85.0, "#81C784", "Good (65-85 kg/ha)"),
                (85.0, 250.0, "#2E7D32", "High (>=85 kg/ha)"),
            ]
            myRenderer = LaLayerStyles._graduatedFillRenderer("soil_n_kg_ha", myRangesSpec, myDefaultOutline)

        elif theMode == "exposed_edge":
            if "exposed_edge_m" not in myFieldNames:
                return False
            myRangesSpec = [
                (0.0, 1.0, "#81C784", "Buffered (0 m)"),
                (1.0, 100.0, "#FFF176", "Low (1-100 m)"),
                (100.0, 250.0, "#FB8C00", "Moderate (100-250 m)"),
                (250.0, 10000.0, "#C62828", "High conflict (>=250 m)"),
            ]
            myRenderer = LaLayerStyles._graduatedFillRenderer("exposed_edge_m", myRangesSpec, myDefaultOutline)

        elif theMode == "tenure_tier":
            if "tenure_tier" not in myFieldNames:
                return False
            mySpecs = [
                ("core_elite", "#DAA520", "Core / founding"),
                ("mid_ring", "#26A69A", "Middle ring"),
                ("outer_frontier", "#78909C", "Outer frontier"),
            ]
            myCategories = []
            for myVal, myColour, myLabel in mySpecs:
                mySymbol = QgsFillSymbol.createSimple({
                    "color": myColour,
                    "outline_color": myDefaultOutline,
                    "outline_width": "0.2",
                })
                mySymbol.setOpacity(0.78)
                myCategories.append(QgsRendererCategory(myVal, mySymbol, myLabel))
            myFallback = QgsFillSymbol.createSimple({
                "color": "#BDBDBD",
                "outline_color": myDefaultOutline,
                "outline_width": "0.2",
            })
            myFallback.setOpacity(0.55)
            myCategories.append(QgsRendererCategory("", myFallback, "Other"))
            myRenderer = QgsCategorizedSymbolRenderer("tenure_tier", myCategories)

        else:
            return False

        theLayer.setRenderer(myRenderer)
        theLayer.triggerRepaint()
        return True

    @staticmethod
    def _graduatedFillRenderer(theField: str, theRangesSpec, theOutline: str) -> QgsGraduatedSymbolRenderer:
        myRanges = []
        for myLow, myHigh, myColour, myLabel in theRangesSpec:
            mySymbol = QgsFillSymbol.createSimple({
                "color": myColour,
                "outline_color": theOutline,
                "outline_width": "0.2",
            })
            mySymbol.setOpacity(0.80)
            myRanges.append(QgsRendererRange(myLow, myHigh, mySymbol, myLabel))
        return QgsGraduatedSymbolRenderer(theField, myRanges)

    @staticmethod
    def applyCropStateRasterStyle(theLayer: QgsRasterLayer) -> None:
        """Style a crop-state raster (1=sown, 2=fallow, 3=perennial; 0=transparent)."""
        myClasses = [
            QgsPalettedRasterRenderer.Class(1, QColor(76, 175, 80, 195), "Sown cropland"),
            QgsPalettedRasterRenderer.Class(2, QColor(230, 213, 172, 185), "Rested fallow"),
            QgsPalettedRasterRenderer.Class(3, QColor(85, 107, 47, 210), "Perennial"),
        ]
        myRenderer = QgsPalettedRasterRenderer(theLayer.dataProvider(), 1, myClasses)
        theLayer.setRenderer(myRenderer)
        theLayer.triggerRepaint()

    @staticmethod
    def applyCanalsStyle(theLayer: QgsVectorLayer) -> None:
        """Two-layer blue-cased cyan line style for gravity-fed irrigation canals."""
        mySymbol = QgsLineSymbol()
        myCasing = QgsSimpleLineSymbolLayer(QColor("#1565C0"), 1.0)
        myCore = QgsSimpleLineSymbolLayer(QColor("#4FC3F7"), 0.4)
        mySymbol.changeSymbolLayer(0, myCasing)
        mySymbol.appendSymbolLayer(myCore)
        theLayer.setRenderer(QgsSingleSymbolRenderer(mySymbol))
        theLayer.triggerRepaint()

    @staticmethod
    def applyFootpathsStyle(theLayer: QgsVectorLayer) -> None:
        """Categorize farmer footpaths by ``erosion_risk`` (Low / Moderate / High)."""
        mySpecs = [
            ("Low", "121,85,72,190", "0.35", "solid", "Low erosion risk"),
            ("Moderate", "239,108,0,225", "0.6", "dash", "Moderate erosion risk"),
            ("High", "198,40,40,245", "0.95", "solid", "High viticulture/steep erosion risk"),
        ]
        myCategories = []
        for myVal, myColour, myWidth, myStyle, myLabel in mySpecs:
            mySym = QgsLineSymbol.createSimple({
                "color": myColour,
                "width": myWidth,
                "line_style": myStyle,
            })
            myCategories.append(QgsRendererCategory(myVal, mySym, myLabel))
        theLayer.setRenderer(QgsCategorizedSymbolRenderer("erosion_risk", myCategories))
        theLayer.triggerRepaint()

    @staticmethod
    def applyDrovewaysStyle(theLayer: QgsVectorLayer) -> None:
        """Terracotta dashed corridor style for livestock droveways."""
        mySym = QgsLineSymbol.createSimple({
            "color": "191,54,12,235",
            "width": "1.05",
            "line_style": "dash",
        })
        theLayer.setRenderer(QgsSingleSymbolRenderer(mySym))
        theLayer.triggerRepaint()

    @staticmethod
    def applyTrafficDensityStyle(theLayer: QgsRasterLayer) -> None:
        """Single-band pseudocolor ramp for footpath wear density (0 transparent -> dark red peak)."""
        myStats = theLayer.dataProvider().bandStatistics(1)
        myMax = max(2.0, float(myStats.maximumValue))
        myMid = max(2.0, myMax * 0.4)
        if myMid >= myMax:
            myMid = 1.0 + (myMax - 1.0) * 0.5
        myItems = [
            QgsColorRampShader.ColorRampItem(0.0, QColor(255, 255, 255, 0), "0 (unused)"),
            QgsColorRampShader.ColorRampItem(0.99, QColor(255, 255, 255, 0), ""),
            QgsColorRampShader.ColorRampItem(1.0, QColor(255, 241, 118, 175), "1 pass"),
            QgsColorRampShader.ColorRampItem(myMid, QColor(251, 140, 0, 205), "Moderate wear"),
            QgsColorRampShader.ColorRampItem(myMax, QColor(183, 28, 28, 235), f"Peak ({int(round(myMax))} passes)"),
        ]
        myShaderFunction = QgsColorRampShader()
        myShaderFunction.setColorRampType(QgsColorRampShader.Interpolated)
        myShaderFunction.setColorRampItemList(myItems)
        myShader = QgsRasterShader()
        myShader.setRasterShaderFunction(myShaderFunction)
        myRenderer = QgsSingleBandPseudoColorRenderer(theLayer.dataProvider(), 1, myShader)
        myRenderer.setClassificationMin(0.0)
        myRenderer.setClassificationMax(myMax)
        theLayer.setRenderer(myRenderer)
        theLayer.setOpacity(0.75)
        theLayer.triggerRepaint()

    @staticmethod
    def applyHamletsStyle(theLayer: QgsVectorLayer) -> None:
        """Categorize satellite pastoral hamlets by ``active`` (1/0) and enable crisp buffered labels."""
        myActiveSym = QgsMarkerSymbol.createSimple({
            "name": "triangle",
            "color": "255,193,7,255",
            "outline_color": "27,94,32,255",
            "outline_width": "0.55",
            "size": "4.4",
        })
        myAbandonedSym = QgsMarkerSymbol.createSimple({
            "name": "circle",
            "color": "224,224,224,185",
            "outline_color": "183,28,28,220",
            "outline_width": "0.5",
            "size": "3.4",
        })
        myCategories = [
            QgsRendererCategory(1, myActiveSym, "Active pastoral hamlet"),
            QgsRendererCategory(0, myAbandonedSym, "Engulfed / abandoned hamlet"),
        ]
        theLayer.setRenderer(QgsCategorizedSymbolRenderer("active", myCategories))

        myPal = QgsPalLayerSettings()
        myPal.fieldName = "'H' || \"hamlet_id\" || ' (Yr ' || \"founded_yr\" || ')'"
        myPal.isExpression = True
        myFormat = QgsTextFormat()
        myFont = QFont("Sans Serif")
        myFont.setPointSizeF(8.5)
        myFont.setBold(True)
        myFormat.setFont(myFont)
        myFormat.setSize(8.5)
        myFormat.setColor(QColor("#222222"))
        myBuffer = QgsTextBufferSettings()
        myBuffer.setEnabled(True)
        myBuffer.setSize(0.8)
        myBuffer.setColor(QColor(255, 255, 255, 235))
        myFormat.setBuffer(myBuffer)
        myPal.setFormat(myFormat)
        theLayer.setLabeling(QgsVectorLayerSimpleLabeling(myPal))
        theLayer.setLabelsEnabled(True)
        theLayer.triggerRepaint()
