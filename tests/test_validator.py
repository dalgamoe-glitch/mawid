import copy
from pathlib import Path

import pytest

from mawid.parser import parse_business_file
from mawid.validator import ValidationError, validate

EXAMPLE = Path(__file__).parent.parent / "businesses" / "city-dental.md"


def base_data(**overrides) -> dict:
    data = {
        "slug": "test-biz",
        "name": "Test Biz",
        "name_ar": "بزنس تجريبي",
        "vertical": "clinic",
        "timezone": "Asia/Amman",
        "owner_wa": "+962790000000",
        "hours": {"sun": ["09:00-13:00"]},
        "services": [
            {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30, "price_jod": 10}
        ],
    }
    data.update(overrides)
    return data


def test_the_spec_example_file_passes_validation():
    data, body = parse_business_file(EXAMPLE.read_text(encoding="utf-8"))
    warnings = validate(data, body)
    assert warnings == []


def test_base_data_is_itself_valid():
    validate(base_data())


@pytest.mark.parametrize("missing", ["slug", "name", "name_ar", "vertical", "timezone", "owner_wa", "hours", "services"])
def test_missing_required_key_fails(missing):
    data = base_data()
    del data[missing]
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert missing in str(exc.value)


def test_unknown_top_level_key_suggests_correction():
    data = base_data()
    data["timzeone"] = "Asia/Amman"
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "did you mean 'timezone'" in str(exc.value)


def test_unknown_service_key_suggests_correction():
    data = base_data()
    data["services"][0]["duation_min"] = 30
    del data["services"][0]["duration_min"]
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "did you mean 'duration_min'" in str(exc.value)


def test_invalid_vertical_fails():
    data = base_data(vertical="restaurant")
    with pytest.raises(ValidationError):
        validate(data)


def test_invalid_timezone_fails():
    data = base_data(timezone="Mars/Phobos")
    with pytest.raises(ValidationError):
        validate(data)


def test_invalid_e164_owner_wa_fails():
    data = base_data(owner_wa="0795555555")
    with pytest.raises(ValidationError):
        validate(data)


@pytest.mark.parametrize("granularity", [0, -10, 40, 7])
def test_slot_granularity_must_divide_60(granularity):
    data = base_data(slot_granularity_min=granularity)
    with pytest.raises(ValidationError):
        validate(data)


def test_negative_min_lead_fails():
    data = base_data(min_lead_min=-1)
    with pytest.raises(ValidationError):
        validate(data)


def test_duration_min_below_five_fails():
    data = base_data()
    data["services"][0]["duration_min"] = 4
    with pytest.raises(ValidationError):
        validate(data)


def test_duration_min_required_for_bookable_service():
    data = base_data()
    del data["services"][0]["duration_min"]
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "duration_min is required" in str(exc.value)


def test_non_bookable_service_may_omit_duration():
    data = base_data(
        services=[
            {"key": "checkup", "name": "Checkup", "name_ar": "كشف", "duration_min": 30},
            {"key": "info-only", "name": "Consult by phone", "name_ar": "استشارة هاتفية", "bookable": False},
        ]
    )
    validate(data)


def test_duplicate_service_key_fails():
    data = base_data()
    data["services"].append(copy.deepcopy(data["services"][0]))
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "duplicate key" in str(exc.value)


def test_service_key_bad_characters_fails():
    data = base_data()
    data["services"][0]["key"] = "Check Up!"
    with pytest.raises(ValidationError):
        validate(data)


def test_no_bookable_service_fails():
    data = base_data(services=[{"key": "x", "name": "X", "name_ar": "س", "bookable": False}])
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "at least one bookable service" in str(exc.value)


def test_hour_range_start_after_end_fails():
    data = base_data(hours={"sun": ["13:00-09:00"]})
    with pytest.raises(ValidationError):
        validate(data)


def test_overlapping_hour_ranges_fail():
    data = base_data(hours={"sun": ["09:00-13:00", "12:00-15:00"]})
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "overlap" in str(exc.value)


def test_unknown_weekday_suggests_correction():
    data = base_data(hours={"sunday": ["09:00-13:00"]})
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "did you mean 'sun'" in str(exc.value)


def test_malformed_hour_range_fails():
    data = base_data(hours={"sun": ["9am-1pm"]})
    with pytest.raises(ValidationError):
        validate(data)


def test_exception_with_both_closed_and_open_fails():
    data = base_data(exceptions=[{"date": "2026-08-14", "closed": True, "open": ["09:00-12:00"]}])
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "not both" in str(exc.value)


def test_exception_with_neither_closed_nor_open_fails():
    data = base_data(exceptions=[{"date": "2026-08-14", "reason_ar": "؟"}])
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "either" in str(exc.value)


def test_exception_invalid_date_fails():
    data = base_data(exceptions=[{"date": "14-08-2026", "closed": True}])
    with pytest.raises(ValidationError):
        validate(data)


def test_exception_multiple_open_ranges_unsupported_by_schema():
    data = base_data(exceptions=[{"date": "2026-08-14", "open": ["09:00-12:00", "14:00-16:00"]}])
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "one range per exception date" in str(exc.value)


def test_unknown_exception_key_suggests_correction():
    data = base_data(exceptions=[{"date": "2026-08-14", "closed": True, "raeson_ar": "x"}])
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert "did you mean 'reason_ar'" in str(exc.value)


def test_knowledge_body_over_cap_fails():
    with pytest.raises(ValidationError) as exc:
        validate(base_data(), body="x" * 6001)
    assert "exceeds the 6000-char cap" in str(exc.value)


def test_knowledge_body_over_warn_threshold_warns_not_fails():
    warnings = validate(base_data(), body="x" * 4500)
    assert any("4500" in w for w in warnings)


def test_validator_collects_all_errors_at_once():
    data = base_data(owner_wa="not-a-number", vertical="nope")
    del data["slug"]
    with pytest.raises(ValidationError) as exc:
        validate(data)
    assert len(exc.value.errors) >= 3
