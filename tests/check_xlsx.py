"""Independent, offline checks of exported cell values (not a full OOXML validator)."""
import io
import math
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
ERRORS = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA"}


def check_xlsx_bytes(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None, "ZIP CRC check failed"
        for name in archive.namelist():
            if not name.endswith((".xml", ".rels")):
                continue
            root = ET.fromstring(archive.read(name))
            if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name):
                continue
            seen = set()
            for cell in root.findall(".//s:sheetData/s:row/s:c", NS):
                ref = cell.get("r")
                where = f"{name}:{ref}"
                assert ref not in seen, f"{where}: duplicate cell"
                seen.add(ref)
                kind = cell.get("t", "n")
                value = cell.findtext("s:v", default="", namespaces=NS)
                formula = cell.findtext("s:f", default="", namespaces=NS)
                if kind == "e":
                    assert value in ERRORS, f"{where}: invalid Excel error cache"
                elif kind == "n" and value:
                    assert math.isfinite(float(value)), f"{where}: invalid numeric cache"
                elif kind == "b":
                    assert value in {"0", "1"}, f"{where}: invalid Boolean cache"
                link = re.fullmatch(r'HYPERLINK\("[^"]*","((?:[^"]|"")*)"\)', formula, re.I)
                if link:
                    assert kind == "str", f"{where}: hyperlink needs a string cache"
                    assert value == link[1].replace('""', '"'), f"{where}: hyperlink label cache differs"


if __name__ == "__main__":
    for filename in sys.argv[1:]:
        check_xlsx_bytes(Path(filename).read_bytes())
        print(f"ZIP/XML cell checks passed: {filename}")
