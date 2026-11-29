"""Import reported Penta3 totals from India Data Portal's public HMIS extract."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import pandas as pd

ENDPOINT = "https://ckandev.indiadataportal.com/api/3/action/datastore_search"
RESOURCE = "bd560c85-ba92-4364-9e31-7411c93e4989"
PAGE_SIZE = 10_000
KEY = ["state_code", "district_code", "subdistrict_code", "date"]
VALUE = "child_penta3"


def fetch_page(offset: int) -> dict:
    query = urlencode({
        "resource_id": RESOURCE, "fields": ",".join(["_id", *KEY, VALUE]),
        "filters": json.dumps({"sector": "Total"}), "sort": "_id asc",
        "limit": PAGE_SIZE, "offset": offset,
    })
    with urlopen(f"{ENDPOINT}?{query}", timeout=45) as response:
        payload = json.load(response)
    if not payload["success"]:
        raise ValueError(f"HMIS API failed at offset {offset}.")
    return payload["result"]


def aggregate(records: list[dict]) -> tuple[pd.DataFrame, dict]:
    rows = pd.DataFrame(records)
    for column in KEY[:3]:
        rows[column] = rows[column].astype("string").str.strip()
    valid = rows[KEY[:3]].apply(lambda values: values.str.fullmatch(r"[0-9]+").fillna(False)).all(axis=1)
    valid &= rows["date"].str.fullmatch(r"[0-9]{4}-[0-9]{2}-01").fillna(False)
    rows = rows.loc[valid, [*KEY, VALUE]].copy()
    excluded_invalid_keys = len(records) - len(rows)
    rows[VALUE] = pd.to_numeric(rows[VALUE], errors="coerce")
    rows.loc[~(rows[VALUE].ge(0) & rows[VALUE].mod(1).eq(0)), VALUE] = None
    rows = rows.drop_duplicates()
    ambiguous = rows.duplicated(KEY, keep=False)
    conflicting_keys = len(rows.loc[ambiguous, KEY].drop_duplicates())
    # Keep ambiguous keys as missing so a district month's coverage check fails.
    rows.loc[ambiguous, VALUE] = None
    rows = rows.drop_duplicates(KEY)
    district = KEY[:2]
    expected = rows.groupby(district)["subdistrict_code"].nunique().rename("expected_subdistricts")
    totals = rows.groupby([*district, "date"])[VALUE].agg(["sum", "count"]).join(expected, on=district)
    complete = totals.loc[totals["count"] == totals["expected_subdistricts"]].reset_index()
    panel = pd.DataFrame({
        "district_id": complete.state_code + ":" + complete.district_code,
        "month_start": complete.date,
        "penta3_doses_administered": complete["sum"].astype("int64"),
    }).sort_values(["district_id", "month_start"])
    metadata = {
        "publisher": "India Data Portal, from Ministry of Health & Family Welfare HMIS",
        "api": ENDPOINT, "resource_id": RESOURCE, "source_records_total_sector": len(records),
        "excluded_invalid_key_records": excluded_invalid_keys,
        "ambiguous_subdistrict_month_keys": conflicting_keys,
        "excluded_incomplete_district_months": len(totals) - len(complete),
        "output_district_months": len(panel), "districts": panel.district_id.nunique(),
        "method": "Total sector only. Sum across subdistricts. Keep a district-month only when all subdistricts observed in that district across the extract have one valid count. Keep reported zero counts.",
    }
    return panel, metadata


def run(output: Path) -> None:
    first = fetch_page(0)
    total = first["total"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        pages = [first, *pool.map(fetch_page, range(PAGE_SIZE, total, PAGE_SIZE))]
    records = [row for page in pages for row in page["records"]]
    if len(records) != total or len({row["_id"] for row in records}) != total:
        raise ValueError("Incomplete or duplicated HMIS API download.")
    panel, metadata = aggregate(records)
    if panel.empty:
        raise ValueError("No complete district-month Penta3 observations.")
    output.mkdir(parents=True, exist_ok=True)
    panel.to_csv(output / "district_penta3.csv", index=False)
    (output / "source.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/hmis"))
    run(parser.parse_args().output)
