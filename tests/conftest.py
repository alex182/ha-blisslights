"""Load the protocol modules on their own, without Home Assistant."""

import importlib.util
from pathlib import Path
import sys
import types

ROOT = Path(__file__).parent.parent / "custom_components" / "blisslights"

package = types.ModuleType("blisslights")
package.__path__ = [str(ROOT)]
sys.modules["blisslights"] = package

if importlib.util.find_spec("bleak") is None:
    bleak = types.ModuleType("bleak")
    bleak.__path__ = []
    bleak_exc = types.ModuleType("bleak.exc")
    bleak_exc.BleakError = type("BleakError", (Exception,), {})
    sys.modules["bleak"] = bleak
    sys.modules["bleak.exc"] = bleak_exc
