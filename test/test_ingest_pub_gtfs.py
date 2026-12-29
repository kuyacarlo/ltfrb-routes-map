"""Unit tests for scripts/ingest_pub_gtfs.py."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ingest_pub_gtfs as pub  # noqa: E402


def _write_gtfs(gtfs_dir: Path) -> None:
    gtfs_dir.mkdir(parents=True, exist_ok=True)
    (gtfs_dir / "stops.txt").write_text(
        "stop_id,stop_name,stop_lat,stop_lon\n"
        "S1,Alabang Starmall,14.419,121.046\n"
        "S2,Ayala Ave,14.554,121.024\n"
        "S3,Fairview Terminal,14.734,121.057\n",
        encoding="utf-8",
    )
    (gtfs_dir / "routes.txt").write_text(
        "route_id,agency_id,route_short_name,route_long_name,route_type\n"
        "LTFRB_PUB1,LTFRB,Alabang - Fairview,Alabang Fairview,3\n"
        "LTFRB_PUB2,LTFRB,Alabang - Fairview,Alabang Fairview,3\n"
        "LTFRB_PUJ1,LTFRB,Jeep,Jeep Route,3\n",
        encoding="utf-8",
    )
    (gtfs_dir / "trips.txt").write_text(
        "route_id,service_id,trip_id\n"
        "LTFRB_PUB1,WK,T1\n"
        "LTFRB_PUB2,WK,T2\n"
        "LTFRB_PUJ1,WK,T3\n",
        encoding="utf-8",
    )
    (gtfs_dir / "stop_times.txt").write_text(
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        "T1,08:00:00,08:00:00,S1,1\n"
        "T1,08:30:00,08:30:00,S2,2\n"
        "T1,09:00:00,09:00:00,S3,3\n"
        "T2,08:00:00,08:00:00,S3,1\n"
        "T2,09:00:00,09:00:00,S1,2\n"
        "T3,08:00:00,08:00:00,S1,1\n",
        encoding="utf-8",
    )


def test_ingest_dedups_pub_and_is_idempotent(tmp_path: Path):
    gtfs_dir = tmp_path / "gtfs"
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    _write_gtfs(gtfs_dir)

    (web_dir / "routes.json").write_text(json.dumps([
        {"id": 0, "region": "ncr", "transpo_type": "PUJ", "route_name": "EXISTING", "source_file": "puj.csv"}
    ]), encoding="utf-8")
    (web_dir / "geo.json").write_text(json.dumps([
        {"id": 0, "origin": None, "origin_status": "unknown", "destination": None, "destination_status": "unknown"}
    ]), encoding="utf-8")
    (web_dir / "geometry.json").write_text(json.dumps({}), encoding="utf-8")

    s1 = pub.merge_into_web(gtfs_dir, web_dir)
    assert s1 == {"added_pub": 1, "total_routes": 2, "total_geom": 1}

    # Re-running must stay idempotent
    s2 = pub.merge_into_web(gtfs_dir, web_dir)
    assert s2 == {"added_pub": 1, "total_routes": 2, "total_geom": 1}

    routes = json.loads((web_dir / "routes.json").read_text(encoding="utf-8"))
    assert routes[1]["transpo_type"] == "PUB"
    assert routes[1]["origin"] == "Alabang Starmall"
    assert routes[1]["destination"] == "Fairview Terminal"
    geom = json.loads((web_dir / "geometry.json").read_text(encoding="utf-8"))
    assert len(geom["1"]) >= 2
