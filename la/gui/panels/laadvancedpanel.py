"""Advanced section: precision, live preview, common-land value, developer console."""

from typing import Optional

from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QPushButton, QVBoxLayout, QWidget
from qgis.gui import QgsCollapsibleGroupBox, QgsDoubleSpinBox, QgsSpinBox

from la.gui.lascenariocontroller import LaScenarioController
from la.lib.la import AreaUnits, EnergyType
from la.lib.lautils import LaUtils


class LaAdvancedPanel(QgsCollapsibleGroupBox):
    """Rarely-touched settings; collapsed by default."""

    def __init__(self, theController: LaScenarioController, parent: Optional[QWidget] = None) -> None:
        super().__init__("Advanced", parent)
        self.setObjectName("grpAdvanced")
        self.setSaveCollapsedState(True)
        self.setSettingGroup("landuseAnalyst/panels")
        self.setCollapsed(True)
        self.mController = theController
        self._mLoading = False

        myLayout = QVBoxLayout(self)
        myForm = QFormLayout()
        myForm.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.sbPrecision = QgsSpinBox(self)
        self.sbPrecision.setObjectName("sbPrecision")
        self.sbPrecision.setRange(1, 50)
        self.sbPrecision.setSuffix(" %")
        self.sbPrecision.setToolTip(
            "Catchment search stops when the found area is within ± precision/2 of the target (thesis: 5 %).")
        myForm.addRow("Precision", self.sbPrecision)

        self.sbCommonLandValue = QgsDoubleSpinBox(self)
        self.sbCommonLandValue.setObjectName("sbCommonLandValue")
        self.sbCommonLandValue.setRange(0, 1e9)
        self.sbCommonLandValue.setDecimals(0)
        self.sbCommonLandValue.setToolTip("Area of common land available to the settlement.")
        myUnitsRow = QHBoxLayout()
        myUnitsRow.addWidget(self.sbCommonLandValue, 1)
        self.cboAreaUnits = QComboBox(self)
        self.cboAreaUnits.setObjectName("cboAreaUnits")
        self.cboAreaUnits.addItems(["Hectare", "Dunum"])
        myUnitsRow.addWidget(self.cboAreaUnits)
        myForm.addRow("Common land", myUnitsRow)

        self.cboEnergyType = QComboBox(self)
        self.cboEnergyType.setObjectName("cboEnergyType")
        self.cboEnergyType.addItems(["KCalories", "TDN"])
        self.cboEnergyType.setToolTip("Energy unit of the specific grazing land food value.")
        myForm.addRow("Land energy unit", self.cboEnergyType)

        self.sbWoolTarget = QgsDoubleSpinBox(self)
        self.sbWoolTarget.setObjectName("sbWoolTarget")
        self.sbWoolTarget.setRange(0.0, 20.0)
        self.sbWoolTarget.setSingleStep(0.25)
        self.sbWoolTarget.setDecimals(2)
        self.sbWoolTarget.setSuffix(" kg / person / yr")
        self.sbWoolTarget.setToolTip(
            "Optional textile wool target (thesis § 4.2.4 fn. 4.11). "
            "0.00 = byproduct fleece accounting only; >0 adds dedicated adult wool wethers "
            "and grazing area when breeding-herd wool falls short."
        )
        myForm.addRow("Wool target", self.sbWoolTarget)

        self.sbHouseholdSize = QgsDoubleSpinBox(self)
        self.sbHouseholdSize.setObjectName("sbHouseholdSize")
        self.sbHouseholdSize.setRange(2.0, 20.0)
        self.sbHouseholdSize.setSingleStep(0.5)
        self.sbHouseholdSize.setDecimals(1)
        self.sbHouseholdSize.setSuffix(" people")
        self.sbHouseholdSize.setToolTip(
            "Mean household size for disaggregating population into farming units and livestock per household "
            "(thesis § 7.2 p. 364)."
        )
        myForm.addRow("Household size", self.sbHouseholdSize)

        self.sbTargetParcelHa = QgsDoubleSpinBox(self)
        self.sbTargetParcelHa.setObjectName("sbTargetParcelHa")
        self.sbTargetParcelHa.setRange(0.10, 5.00)
        self.sbTargetParcelHa.setSingleStep(0.25)
        self.sbTargetParcelHa.setDecimals(2)
        self.sbTargetParcelHa.setSuffix(" ha")
        self.sbTargetParcelHa.setToolTip(
            "Target manageable ard-plough field parcel size (ha) for patchwork edge-conflict estimates."
        )
        myForm.addRow("Target parcel size", self.sbTargetParcelHa)

        self.cboFieldLayoutRegime = QComboBox(self)
        self.cboFieldLayoutRegime.setObjectName("cboFieldLayoutRegime")
        self.cboFieldLayoutRegime.addItem("Scattered patchwork", "scattered")
        self.cboFieldLayoutRegime.addItem("Generational rings (thesis)", "generational")
        self.cboFieldLayoutRegime.addItem("Block-fallowed (musha')", "block_fallow")
        self.cboFieldLayoutRegime.setToolTip(
            "Spatial crop–fallow layout used to compute unfenced ('no barbed wire') perimeter conflict "
            "and herding vigilance demand."
        )
        myForm.addRow("Field layout", self.cboFieldLayoutRegime)

        self.cboConfinementStrategy = QComboBox(self)
        self.cboConfinementStrategy.setObjectName("cboConfinementStrategy")
        self.cboConfinementStrategy.addItem("Night folding / hurdling (fallow)", "night_folding")
        self.cboConfinementStrategy.addItem("Extensive fallow grazing", "extensive_grazing")
        self.cboConfinementStrategy.addItem("Stall / corral + inner-ring carting", "stall_corral")
        self.cboConfinementStrategy.addItem("Pig rooting + autumn folding", "integrated_rooting_folding")
        self.cboConfinementStrategy.setToolTip(
            "Livestock confinement regime governing in-situ fallow manuring, NH3 volatilization, "
            "weed suppression, and wet-soil hoof compaction vs. pig rooting."
        )
        myForm.addRow("Animal confinement", self.cboConfinementStrategy)

        self.sbDungDiversionPct = QgsDoubleSpinBox(self)
        self.sbDungDiversionPct.setObjectName("sbDungDiversionPct")
        self.sbDungDiversionPct.setRange(0.0, 100.0)
        self.sbDungDiversionPct.setSingleStep(5.0)
        self.sbDungDiversionPct.setDecimals(0)
        self.sbDungDiversionPct.setSuffix(" %")
        self.sbDungDiversionPct.setToolTip(
            "Share of collectable corral/stall dung diverted for cooking fuel (tabun cakes) "
            "and mudbrick/plaster temper rather than returned to cropland."
        )
        myForm.addRow("Dung to fuel/temper", self.sbDungDiversionPct)
        myLayout.addLayout(myForm)

        self.cbDistanceGradedParcels = QCheckBox(
            "Scale parcel size by distance (small inner gardens -> larger outer fields)",
            self,
        )
        self.cbDistanceGradedParcels.setObjectName("cbDistanceGradedParcels")
        self.cbDistanceGradedParcels.setToolTip(
            "Places smaller intensive plots (~0.25 ha) near the settlement and larger ard-ploughed "
            "fields (~1.0 ha) further out (Halstead 2014; Styring et al. 2017)."
        )
        myLayout.addWidget(self.cbDistanceGradedParcels)

        self.cbEnableLegumeFertility = QCheckBox(
            "Adjust cereal fallow for legume nitrogen fixation (thesis § 5.5)", self
        )
        self.cbEnableLegumeFertility.setObjectName("cbEnableLegumeFertility")
        self.cbEnableLegumeFertility.setToolTip(
            "Checked: legume-rich rotations (>=25% pulses) reduce cereal bare fallow down to 0.50x; "
            "low-legume cereal monocultures (<10% pulses) require up to 1.25x longer fallow. "
            "Unchecked: soil nitrogen balance is still reported in the Seasonal & Agronomy tab without altering areas."
        )
        myLayout.addWidget(self.cbEnableLegumeFertility)

        self.cbLivePreview = QCheckBox("Recalculate the diet while I change inputs", self)
        self.cbLivePreview.setObjectName("cbLivePreview")
        self.cbLivePreview.setChecked(True)
        myLayout.addWidget(self.cbLivePreview)

        self.pbnDeveloperConsole = QPushButton("Developer console…", self)
        self.pbnDeveloperConsole.setObjectName("pbnDeveloperConsole")
        self.pbnDeveloperConsole.setToolTip("Show the debug log with per-component filters.")
        myLayout.addWidget(self.pbnDeveloperConsole)

        self.sbPrecision.valueChanged.connect(lambda v: self._set(self.mController.setPrecision, v))
        self.sbCommonLandValue.valueChanged.connect(lambda _v: self._pushCommonLand())
        self.cboAreaUnits.currentIndexChanged.connect(lambda _i: self._pushCommonLand())
        self.cboEnergyType.currentIndexChanged.connect(self._onEnergyTypeChanged)
        self.sbWoolTarget.valueChanged.connect(lambda v: self._set(self.mController.setWoolTargetKgPerPerson, v))
        self.sbHouseholdSize.valueChanged.connect(lambda v: self._set(self.mController.setHouseholdSize, v))
        self.sbTargetParcelHa.valueChanged.connect(lambda v: self._set(self.mController.setTargetParcelHa, v))
        self.cboFieldLayoutRegime.currentIndexChanged.connect(
            lambda idx: self._set(self.mController.setFieldLayoutRegime, self.cboFieldLayoutRegime.itemData(idx))
        )
        self.cboConfinementStrategy.currentIndexChanged.connect(
            lambda idx: self._set(self.mController.setConfinementStrategy, self.cboConfinementStrategy.itemData(idx))
        )
        self.sbDungDiversionPct.valueChanged.connect(lambda v: self._set(self.mController.setDungDiversionPct, v))
        self.cbDistanceGradedParcels.toggled.connect(lambda v: self._set(self.mController.setDistanceGradedParcels, v))
        self.cbEnableLegumeFertility.toggled.connect(lambda v: self._set(self.mController.setEnableLegumeFertility, v))
        self.cbLivePreview.toggled.connect(self.mController.setLivePreview)
        self.pbnDeveloperConsole.clicked.connect(self._openDeveloperConsole)
        self.loadFromController()

    def _set(self, theSetter, theValue) -> None:
        if not self._mLoading:
            theSetter(theValue)

    def _pushCommonLand(self) -> None:
        if self._mLoading:
            return
        myUnits = AreaUnits.Dunum if self.cboAreaUnits.currentText() == "Dunum" else AreaUnits.Hectare
        self.mController.setCommonLandValue(self.sbCommonLandValue.value(), myUnits)

    def _onEnergyTypeChanged(self, _index: int) -> None:
        if self._mLoading:
            return
        myType = EnergyType.TDN if self.cboEnergyType.currentText() == "TDN" else EnergyType.KCalories
        self.mController.setSpecificLandEnergyType(myType)

    def _openDeveloperConsole(self) -> None:
        from la.gui.ladebugdialog import LaDebugDialog
        LaUtils.debug.setEnabled(True)
        myDialog = LaDebugDialog.get_instance(self.window())
        myDialog.show()
        myDialog.raise_()

    def loadFromController(self) -> None:
        myModel = self.mController.mModel
        self._mLoading = True
        try:
            self.sbPrecision.setValue(int(myModel.mPrecision or 5))
            self.sbCommonLandValue.setValue(float(myModel.mCommonLandValue or 0.0))
            self.cboAreaUnits.setCurrentText("Dunum" if myModel.mCommonLandAreaUnits == AreaUnits.Dunum else "Hectare")
            self.cboEnergyType.setCurrentText("TDN" if myModel.mSpecificLandEnergyType == EnergyType.TDN else "KCalories")
            self.sbWoolTarget.setValue(float(getattr(myModel, "mWoolTargetKgPerPerson", 0.0) or 0.0))
            self.sbHouseholdSize.setValue(float(getattr(myModel, "mHouseholdSize", 6.0) or 6.0))
            self.sbTargetParcelHa.setValue(float(getattr(myModel, "mTargetParcelHa", 0.75) or 0.75))
            myRegime = str(getattr(myModel, "mFieldLayoutRegime", "scattered") or "scattered")
            myRegimeIdx = self.cboFieldLayoutRegime.findData(myRegime)
            self.cboFieldLayoutRegime.setCurrentIndex(myRegimeIdx if myRegimeIdx >= 0 else 0)
            myConf = str(getattr(myModel, "mConfinementStrategy", "night_folding") or "night_folding")
            myConfIdx = self.cboConfinementStrategy.findData(myConf)
            self.cboConfinementStrategy.setCurrentIndex(myConfIdx if myConfIdx >= 0 else 0)
            myDivVal = getattr(myModel, "mDungDiversionPct", 50.0)
            self.sbDungDiversionPct.setValue(float(50.0 if myDivVal is None else myDivVal))
            self.cbDistanceGradedParcels.setChecked(bool(getattr(myModel, "mDistanceGradedParcels", False)))
            self.cbEnableLegumeFertility.setChecked(bool(getattr(myModel, "mEnableLegumeFertility", False)))
            self.cbLivePreview.setChecked(self.mController.mLivePreview)
        finally:
            self._mLoading = False
