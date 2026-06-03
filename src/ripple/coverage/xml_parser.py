"""
xml_parser.py — Parse Python coverage.py XML output (coverage.xml).

WHAT IS coverage.xml?
---------------------
When you run `pytest --cov=src --cov-report=xml`, Python's coverage.py
library writes a file called `coverage.xml`. This file uses the Cobertura
XML format, which looks like:

    <coverage version="7.4.0" ...>
      <packages>
        <package name="src.payments" ...>
          <classes>
            <class name="processor.py" filename="src/payments/processor.py">
              <methods>
                <method name="charge_card" signature="..." ...>
                  <lines>
                    <line number="45" hits="3"/>  ← executed 3 times
                    <line number="46" hits="0"/>  ← never executed
                    <line number="47" hits="1"/>
                  </lines>
                </method>
              </methods>
              <lines>
                <!-- All lines including non-method lines -->
                <line number="10" hits="1"/>
              </lines>
            </class>
          </classes>
        </package>
      </packages>
    </coverage>

HOW WE PARSE IT:
----------------
We use Python's built-in xml.etree.ElementTree (ET) module.
ET reads the XML into a tree of Element objects.

Strategy:
  1. Find all <class> elements (= source files)
  2. For each class, get the filename attribute
  3. For each <method> inside the class, count hit/miss lines
  4. Return {filename: {method_name: CoverageInfo}}

If no <method> elements exist (some coverage.py versions omit them),
we fall back to treating the whole file as one "module-level" entry
using the <lines> block directly.
"""

from __future__ import annotations

import logging
from pathlib import Path
import xml.etree.ElementTree as ET

from ripple.coverage.models import CoverageInfo, CoverageMap

logger = logging.getLogger(__name__)


def parse_coverage_xml(path: Path) -> CoverageMap:
    """
    Parse a coverage.xml file and return a CoverageMap.

    Parameters
    ----------
    path : path to the coverage.xml file

    Returns
    -------
    CoverageMap = {file_path: {fn_name: CoverageInfo}}
    Empty dict if the file cannot be parsed.
    """
    if not path.exists():
        logger.warning("coverage.xml not found: %s", path)
        return {}

    try:
        tree = ET.parse(str(path))
    except ET.ParseError as exc:
        logger.error("Failed to parse coverage.xml: %s", exc)
        return {}

    root = tree.getroot()
    result: CoverageMap = {}

    # <class> elements represent individual source files in coverage.py output
    for class_elem in root.iter("class"):
        filename = class_elem.get("filename", "")
        if not filename:
            continue

        # Normalise path separators (Windows backslash → forward slash)
        filename = filename.replace("\\", "/")

        file_coverage: dict[str, CoverageInfo] = {}

        # Try to extract per-method coverage from <methods><method> elements
        methods_elem = class_elem.find("methods")
        if methods_elem is not None:
            for method_elem in methods_elem.findall("method"):
                fn_name = method_elem.get("name", "")
                if not fn_name:
                    continue
                info = _parse_lines_element(method_elem, filename, fn_name)
                if info is not None:
                    file_coverage[fn_name] = info

        # If no methods found, fall back to file-level coverage
        # (treats the whole file as one entity named after the file stem)
        if not file_coverage:
            stem = Path(filename).stem  # e.g. "processor" from "processor.py"
            info = _parse_lines_element(class_elem, filename, stem)
            if info is not None:
                file_coverage[stem] = info

        if file_coverage:
            result[filename] = file_coverage

    logger.info(
        "Parsed coverage.xml: %d files, %d functions total",
        len(result),
        sum(len(v) for v in result.values()),
    )
    return result


def _parse_lines_element(
    elem: ET.Element,
    filename: str,
    fn_name: str,
) -> CoverageInfo | None:
    """
    Extract hit/miss counts from all <line> children of `elem`.

    A <line> element looks like:  <line number="45" hits="3"/>
      number : source line number (1-based)
      hits   : how many times this line was executed (0 = never)

    Returns CoverageInfo or None if no <line> elements found.
    """
    lines_elem = elem.find("lines")
    if lines_elem is None:
        return None

    line_numbers: list[int] = []
    total = 0
    covered = 0

    for line_elem in lines_elem.findall("line"):
        number_str = line_elem.get("number", "0")
        hits_str   = line_elem.get("hits", "0")

        try:
            number = int(number_str)
            hits   = int(hits_str)
        except ValueError:
            continue   # skip malformed lines

        line_numbers.append(number)
        total += 1
        if hits > 0:
            covered += 1

    if total == 0:
        return None

    line_start = min(line_numbers) if line_numbers else 0
    line_end   = max(line_numbers) if line_numbers else 0

    return CoverageInfo(
        file=filename,
        fn_name=fn_name,
        total_lines=total,
        covered_lines=covered,
        line_start=line_start,
        line_end=line_end,
    )
