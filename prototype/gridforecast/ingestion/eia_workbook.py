"""Read reported hourly cells and original locators from EIA BA workbooks."""

from datetime import UTC, datetime, timedelta
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from openpyxl.utils.cell import column_index_from_string
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH, from_excel

from .eia_csv import EIAInputError


HOURLY_SHEET = "Published Hourly Data"
WORKBOOK_CONTRACT = "eia930-hourly-worksheet-cells-v1"
EPOCHS = {"1900": WINDOWS_EPOCH, "1904": MAC_EPOCH}
WORKBOOK_FIELDS = {"BA", "UTC time", "Demand forecast", "Demand", "Net generation", "Total interchange"}
XML = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RELATIONSHIP_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
CELL_REFERENCE = re.compile(r"([A-Z]{1,3})([1-9][0-9]*)")


def workbook_interval_start(serial, epoch, locator):
    try:
        ending = from_excel(float(serial), epoch=EPOCHS[epoch])
        if not isinstance(ending, datetime) or ending.minute or ending.second or ending.microsecond:
            raise ValueError("Not a whole hour")
        return ending.replace(tzinfo=UTC) - timedelta(hours=1)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise EIAInputError("timestamp_invalid", "Workbook UTC serial must decode to a whole hour.", locator) from error


def _hourly_sheet(book):
    workbook = ET.fromstring(book.read("xl/workbook.xml"))
    matches = workbook.findall(f"{XML}sheets/{XML}sheet[@name='{HOURLY_SHEET}']")
    if len(matches) != 1:
        raise EIAInputError("workbook_invalid", "Expected one published hourly worksheet.")
    sheet_id = matches[0].attrib[RELATIONSHIP_ID]
    relationships = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
    matches = [relation for relation in relationships if relation.get("Id") == sheet_id]
    if len(matches) != 1 or matches[0].get("TargetMode", "Internal") != "Internal":
        raise EIAInputError("workbook_invalid", "Published worksheet must resolve to an internal workbook part.")
    target = matches[0].attrib["Target"]
    part = posixpath.normpath(target.lstrip("/") if target.startswith("/") else f"xl/{target}")
    if not part.startswith("xl/worksheets/"):
        raise EIAInputError("workbook_invalid", "Published worksheet path is invalid.")
    properties = workbook.find(f"{XML}workbookPr")
    flag = properties.get("date1904", "0") if properties is not None else "0"
    if flag not in {"0", "1", "true", "false"}:
        raise EIAInputError("workbook_invalid", "Workbook date system is invalid.")
    return part, "1904" if flag in {"1", "true"} else "1900"


def _string_value(element):
    direct = element.find(f"{XML}t")
    if direct is not None:
        return direct.text or ""
    return "".join(part.text or "" for part in element.findall(f"{XML}r/{XML}t"))


def _cell_value(cell, strings):
    if cell.get("t") == "inlineStr":
        inline = cell.find(f"{XML}is")
        return _string_value(inline) if inline is not None else None
    value = cell.findtext(f"{XML}v")
    if cell.get("t") == "s" and value:
        index = int(value)
        if index < 0:
            raise ValueError("Negative shared string index")
        return strings[index]
    return value or None


def _sheet_rows(stream):
    events = ET.iterparse(stream, events=("start", "end"))
    for event, sheet_data in events:
        if event == "start" and sheet_data.tag == f"{XML}sheetData":
            break
    else:
        raise EIAInputError("workbook_invalid", "Published worksheet has no row data.")
    for event, element in events:
        if event != "end":
            continue
        if element is sheet_data:
            break
        if element.tag == f"{XML}row":
            yield element
            sheet_data.remove(element)


def _row_cells(row, number, strings, locator):
    cells = {}
    previous_column = 0
    for cell in row.iterfind(f"{XML}c"):
        match = CELL_REFERENCE.fullmatch(cell.get("r", ""))
        if not match or match[2] != str(number):
            raise EIAInputError("workbook_invalid", "Worksheet cell has an invalid row or column reference.", locator)
        column = column_index_from_string(match[1])
        if not previous_column < column <= 16384:
            raise EIAInputError("workbook_invalid", "Worksheet column references must be ordered and unique.", locator)
        cells[match[1]] = _cell_value(cell, strings)
        previous_column = column
    return cells


def validate_columns(columns):
    if not isinstance(columns, list) or not all(
        isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str) and isinstance(pair[1], str)
        and re.fullmatch(r"[A-Z]{1,3}", pair[0]) and pair[1].strip() for pair in columns
    ):
        raise EIAInputError("workbook_header", "Expected worksheet column references and nonblank headers.")
    references = [column_index_from_string(column) for column, _ in columns]
    headings = [heading for _, heading in columns]
    if (references != sorted(set(references)) or any(reference > 16384 for reference in references)
            or len(headings) != len(set(headings)) or not WORKBOOK_FIELDS.issubset(headings)):
        raise EIAInputError("workbook_header", "Worksheet header is missing required fields or has duplicate columns.")
    return {heading: column for column, heading in columns}


def extract_hourly_workbook(parent, authority, start, end):
    """Return original column headers and sparse cells for the declared UTC window."""
    try:
        with ZipFile(parent) as book:
            part, epoch = _hourly_sheet(book)
            strings = []
            if "xl/sharedStrings.xml" in book.namelist():
                root = ET.fromstring(book.read("xl/sharedStrings.xml"))
                strings = [_string_value(item) for item in root.iterfind(f"{XML}si")]
            with book.open(part) as stream:
                rows = _sheet_rows(stream)
                first = next(rows, None)
                if first is None or first.get("r") != "1":
                    raise EIAInputError("workbook_header", "Expected an original header at worksheet row 1.")
                columns = [[column, value] for column, value in _row_cells(first, 1, strings, "row:1").items()
                           if value is not None]
                headers = validate_columns(columns)
                utc_column = headers["UTC time"]
                selected = []
                previous_row = 1
                for row in rows:
                    number = int(row.attrib["r"])
                    locator = f"{authority}:{HOURLY_SHEET}!{utc_column}{number}"
                    if not previous_row < number <= 1048576:
                        raise EIAInputError("workbook_invalid", "Worksheet row references must be ordered and unique.", locator)
                    previous_row = number
                    expected_reference = f"{utc_column}{number}"
                    utc_cell = next((cell for cell in row if cell.get("r") == expected_reference), None)
                    serial = _cell_value(utc_cell, strings) if utc_cell is not None else None
                    if serial is None and all(_cell_value(cell, strings) is None for cell in row.iterfind(f"{XML}c")):
                        continue
                    hour = workbook_interval_start(serial, epoch, locator)
                    if start <= hour < end:
                        cells = _row_cells(row, number, strings, locator)
                        if cells.get(headers["BA"]) != authority:
                            raise EIAInputError("scope_invalid", "Worksheet reporter disagrees with its source workbook.", locator)
                        selected.append({"row": number, "cells": cells})
        return {"sheet": HOURLY_SHEET, "epoch": epoch, "columns": columns}, selected
    except EIAInputError:
        raise
    except (OSError, BadZipFile, KeyError, IndexError, ET.ParseError, ValueError) as error:
        raise EIAInputError("workbook_invalid", "Original EIA workbook could not be decoded.", authority) from error
