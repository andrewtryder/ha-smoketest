"""JUnit output for one target. Exclude raw exception, flow and entity data."""

import os
from pathlib import Path
import tempfile
from xml.etree import ElementTree as ET

from . import reporting


def render(report, target):
    suite = ET.Element("testsuite", name=f"ha-smoketest.{target}", time=str(report["duration_seconds"]))
    for row in report["results"]:
        level = reporting.check_type(row)
        case = ET.SubElement(suite, "testcase", classname=f"ha-smoketest.{target}.{level}",
                             name=row["domain"], time=str(row["duration_seconds"] or 0))
        if row["status"] == "FAIL":
            category = reporting.safe_code(row["failure_category"]) or "check_failed"
            ET.SubElement(case, "failure", type=category, message=reporting.hint(row))
        elif row["status"] in ("SKIPPED", "NOT_RUN"):
            ET.SubElement(case, "skipped", message=row["status"])
    if report.get("regression_failed"):
        case = ET.SubElement(suite, "testcase", classname=f"ha-smoketest.{target}", name="baseline")
        ET.SubElement(case, "failure", type="regression", message="Review regression signals in summary.json")
    if report["infrastructure_error"]:
        case = ET.SubElement(suite, "testcase", classname=f"ha-smoketest.{target}", name="runner", time="0")
        ET.SubElement(case, "error", type="infrastructure_error", message=reporting.phase_hint(report["phase"]))
    suite.set("tests", str(len(suite)))
    for attr, tag in (("errors", "error"), ("failures", "failure"), ("skipped", "skipped")):
        suite.set(attr, str(len(suite.findall("testcase/" + tag))))
    ET.indent(suite)
    return ET.tostring(suite, encoding="utf-8", xml_declaration=True)


def write(report, target, folder):
    content = render(report, target)
    folder.mkdir(parents=True, exist_ok=True)
    out = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    tmp = Path(out.name)
    try:
        with out:
            out.write(content)
        os.replace(tmp, folder / "junit.xml")
    finally:
        tmp.unlink(missing_ok=True)
