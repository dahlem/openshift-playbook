"""Kubernetes quantities as bytes, for comparing requested capacities with sizes."""
import re

_UNITS = {"": 1, "k": 10**3, "M": 10**6, "G": 10**9, "T": 10**12, "P": 10**15,
          "Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "Pi": 2**50}


def k8s_bytes(value):
    """'500Gi' -> 536870912000. Raises on anything that is not a storage quantity."""
    m = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]*)\s*", str(value))
    if not m or m.group(2) not in _UNITS:
        raise ValueError(f"not a Kubernetes storage quantity: {value!r}")
    return int(float(m.group(1)) * _UNITS[m.group(2)])


class FilterModule:
    def filters(self):
        return {"k8s_bytes": k8s_bytes}
