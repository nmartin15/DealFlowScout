"""
Shared serialization helpers for converting company dicts to output rows.
Used by both SheetsWriter and BackupWriter.

Company dicts use internal snake_case keys.  Rows are emitted in the order
defined by COLUMN_MAP (which maps internal keys to GMass-friendly camelCase
sheet headers).
"""
import json
from typing import Any, Dict, List

from pipeline.constants import INTERNAL_FIELDS


def cell_value(val: Any) -> Any:
    """Serialize a value for output: dict/list -> JSON string; None -> empty string."""
    if val is None:
        return ""
    if isinstance(val, (dict, list)):
        return json.dumps(val, default=str)
    return val


def company_to_row(company: Dict[str, Any]) -> List[Any]:
    """Convert a company dict (snake_case keys) to a row list in SHEET_COLUMNS order."""
    return [cell_value(company.get(field)) for field in INTERNAL_FIELDS]
