"""Unit tests for consolidate.py terminal parsing edge cases."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location(
    "consolidate", ROOT / "scripts" / "consolidate.py"
)
consolidate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(consolidate)

parse = consolidate.parse_terminals


def test_vv_suffix_variants_stripped():
    for suffix in ["VV", "V.V.", "& VV", "AND V.V.", ", VV", "VV - 2", "V.V.-1"]:
        o, d, via = parse(f"BAGUIO CITY - TUBLAY {suffix}")
        assert (o, d, via) == ("BAGUIO CITY", "TUBLAY", None), suffix


def test_round_trip_suffix_variants_stripped():
    for suffix in ["ROUND TRIP", "TRIP", "ROUND-TRIP"]:
        o, d, via = parse(f"NAGA CITY - LEGAZPI CITY {suffix}")
        assert (o, d, via) == ("NAGA CITY", "LEGAZPI CITY", None), suffix


def test_stacked_suffixes_stripped():
    for s in [
        "A - B, ROUND TRIP VV",
        "A - B V.V., ROUND TRIP",
        "A - B AND ROUND TRIP & VV",
    ]:
        o, d, via = parse(s)
        assert (o, d, via) == ("A", "B", None), s


def test_etc_suffix_truncates_tail():
    o, d, via = parse("A - B ETC. C - D")
    assert (o, d) == ("A", "B")


def test_single_v_via_separator_not_stripped():
    # Bare "V" between place words is a via marker, not return-leg notation.
    assert parse("LIBERTAD V IGNACIO") == ("LIBERTAD V IGNACIO", None, None)


def test_via_keyword_extracted_before_terminal_split():
    assert parse("BAGUIO CITY - TUBLAY VIA CAPONGA") == (
        "BAGUIO CITY", "TUBLAY", "CAPONGA")
    assert parse("A THRU B - C") == ("A", None, "B - C")
    assert parse("A - B THROUGH C VIA D") == ("A", "B", "C VIA D")


def test_empty_and_whitespace_names():
    assert parse("") == (None, None, None)
    assert parse("   ") == (None, None, None)
    assert parse(None) == (None, None, None)


def test_comma_and_unspaced_dash_splits():
    assert parse("MABALACAT, PAMPANGA") == ("MABALACAT", "PAMPANGA", None)
    assert parse("NAGA-LEGAZPI") == ("NAGA", "LEGAZPI", None)


def test_trailing_dangling_separator_cleaned():
    o, d, via = parse("A - B -")
    assert (o, d, via) == ("A", "B", None)


def test_first_dash_only_splits():
    # maxsplit=1: extra separators stay inside the destination
    o, d, via = parse("A - B - C")
    assert (o, d) == ("A", "B - C")
