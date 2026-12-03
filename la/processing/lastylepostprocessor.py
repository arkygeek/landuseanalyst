"""QGIS Processing layer post-processors for automatic map styling."""

from collections import deque
from typing import Callable, Optional

from qgis.core import QgsProcessingLayerPostProcessorInterface

# QGIS Processing wraps `run()` in a transient `createInstance()` clone that is
# destroyed before the main thread runs post-processors on loaded layers. Keep
# recent Python wrappers alive here so PyQGIS virtual dispatch never breaks.
_RECENT_POST_PROCESSORS = deque(maxlen=128)


class LaStylePostProcessor(QgsProcessingLayerPostProcessorInterface):
    """Applies a :class:`LaLayerStyles` callable once QGIS loads a Processing output layer."""

    def __init__(self, theStyleFn: Callable) -> None:
        super().__init__()
        self._mStyleFn = theStyleFn

    def postProcessLayer(self, theLayer, theContext, theFeedback) -> None:
        if theLayer is None or not theLayer.isValid():
            return
        try:
            self._mStyleFn(theLayer)
        except Exception as e:  # cosmetic styling must never abort Processing completion
            if theFeedback is not None:
                theFeedback.pushWarning(f"Could not apply default layer style to '{theLayer.name()}': {e}")


def attachLayerStyle(
    theAlgorithm,
    theContext,
    theLayerId: Optional[str],
    theStyleFn: Callable,
) -> Optional[LaStylePostProcessor]:
    """
    Attach ``LaStylePostProcessor(theStyleFn)`` when ``theContext`` will load ``theLayerId``.

    Stores references on both ``theAlgorithm._mPostProcessors`` and the module's
    bounded queue because QGIS clones the algorithm via ``createInstance()`` and
    destroys that clone when ``run()`` completes.
    """
    if not theLayerId or not theContext.willLoadLayerOnCompletion(theLayerId):
        return None
    if not hasattr(theAlgorithm, "_mPostProcessors") or theAlgorithm._mPostProcessors is None:
        theAlgorithm._mPostProcessors = []
    myProc = LaStylePostProcessor(theStyleFn)
    theAlgorithm._mPostProcessors.append(myProc)
    _RECENT_POST_PROCESSORS.append(myProc)
    theContext.layerToLoadOnCompletionDetails(theLayerId).setPostProcessor(myProc)
    return myProc
