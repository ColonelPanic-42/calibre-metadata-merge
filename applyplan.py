"""Pure comparison and conversion from review values to library writes."""

from copy import deepcopy
from dataclasses import dataclass
import math

from .merge import unique_tags
from .model import CoverResult, FIELDS, FIELD_LABELS, SourceResult, field_value
from .textutil import normalized


@dataclass
class Write:
    field: str
    value: object


class ValidationError(ValueError):
    pass


def plan_writes(current: SourceResult, result_values: dict,
                selected_cover: CoverResult | None = None) -> list[Write]:
    unknown = result_values.keys() - set(FIELDS)
    if unknown:
        raise ValidationError('Unsupported fields: ' + ', '.join(sorted(unknown)))
    invalid = [FIELD_LABELS[field] for field in ('title', 'authors')
               if normalized(field, result_values.get(field, field_value(current, field))) is None]
    if invalid:
        raise ValidationError('Cannot leave ' + ' and '.join(invalid) + ' empty.')
    writes = []
    for field in FIELDS:
        if field not in result_values:
            continue
        value = result_values[field]
        if field == 'rating' and value is not None and (not math.isfinite(value) or not 0 <= value <= 5):
            raise ValidationError('Rating must be between 0 and 5 stars.')
        norm = normalized(field, value)
        if norm == normalized(field, field_value(current, field)):
            continue
        if field == 'series':
            value = (value[0], norm[1]) if norm is not None else (None, 1.0)
        elif field == 'rating':
            value = int(value * 2) if value is not None else None
        elif field == 'tags':
            value = unique_tags(value or [])
        elif field == 'identifiers':
            value = value or {}
        elif field == 'comments':
            value = norm
        elif norm is None:
            value = [] if field == 'languages' else None
        writes.append(Write(field, deepcopy(value)))
    if selected_cover is not None:
        if not isinstance(selected_cover.data, bytes) or not selected_cover.data:
            raise ValidationError('The selected cover has no image data.')
        writes.append(Write('cover', selected_cover.data))
    return writes
