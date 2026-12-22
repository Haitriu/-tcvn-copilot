"""Sinh ba tệp IFC giả cho ifc.cjs: `python make_ifc_sample.py <thư mục>`."""

import sys
from pathlib import Path

from app.drawing.geo import SAMPLE_DIR
from app.drawing.parsers.landxml import parse_landxml
from app.infra import infra_from_road
from app.infra.ifc import export_ifc

BRANCH = r"""#100=IFCALIGNMENT('1Viet0Tay0Tuyen00002$$',$,'Nh\X2\00E1\X0\nh',$,$,#21,$,$);
#101=IFCRELNESTS('1Viet0Tay0Quan0he0001$',$,$,$,#100,(#102));
#102=IFCALIGNMENTHORIZONTAL('1Viet0Tay0BinhDo0001$$',$,$,$,$,$,$);
#103=IFCRELNESTS('1Viet0Tay0Quan0he0002$',$,$,$,#102,(#104));
#104=IFCALIGNMENTSEGMENT('1Viet0Tay0DoanH00001$$',$,$,$,$,$,$,#105);
#105=IFCALIGNMENTHORIZONTALSEGMENT($,$,#52,90.,-500000.,-500000.,100000.,$,.CIRCULARARC.);
"""

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
hand = (SAMPLE_DIR / "tuyen_ifc_viet_tay.ifc").read_text(encoding="ascii")
(out / "nhieu_tuyen.ifc").write_text(hand.replace("\n#1=", "\n" + BRANCH + "#1=", 1), encoding="ascii")
(out / "hinh_khoi.ifc").write_text(
    "ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('IFC2X3'));\nENDSEC;\nDATA;\n#1=IFCWALL('a',$,$,$,$,$,$,$);\nENDSEC;\n"
    "END-ISO-10303-21;\n",
    encoding="ascii",
)
(out / "tuyen_mau.ifc").write_bytes(export_ifc(infra_from_road(parse_landxml(SAMPLE_DIR / "tuyen_mau.xml"))))
