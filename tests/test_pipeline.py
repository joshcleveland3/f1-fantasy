"""End-to-end test of build_data.py against mocked API responses (no network)."""
import json, pathlib, runpy, sys
import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent


def drv(fam, given, num, team, pos, status="Finished"):
    return {"positionText": str(pos), "position": str(pos), "status": status,
            "Driver": {"familyName": fam, "givenName": given, "permanentNumber": str(num)},
            "Constructor": {"name": team}}


def q(fam, given, num, team, pos):
    d = drv(fam, given, num, team, pos); return d


CAL = {"MRData": {"RaceTable": {"Races": [
    {"round": "1", "raceName": "Australian Grand Prix", "date": "2026-03-08", "Circuit": {"Location": {"country": "Australia"}}},
    {"round": "2", "raceName": "Chinese Grand Prix", "date": "2026-03-15", "Sprint": {"date": "2026-03-14"},
     "Circuit": {"Location": {"country": "China"}}}]}}}


def wrap(key, val, extra=None):
    return {"MRData": {"RaceTable": {"Races": [{key: val}]}}}


R2_RACE = [drv("Antonelli", "Kimi", 12, "Mercedes", 1), drv("Russell", "George", 63, "Mercedes", 2),
           drv("Norris", "Lando", 1, "McLaren", None or "R", "Retired")]
R2_QUALI = [q("Antonelli", "Kimi", 12, "Mercedes", 1), q("Russell", "George", 63, "Mercedes", 2), q("Norris", "Lando", 1, "McLaren", 6)]
R2_SPRINT = [drv("Russell", "George", 63, "Mercedes", 1), drv("Norris", "Lando", 1, "McLaren", 4), drv("Antonelli", "Kimi", 12, "Mercedes", 5)]
R1_RACE = [drv("Russell", "George", 63, "Mercedes", 1), drv("Antonelli", "Kimi", 12, "Mercedes", 2)]
R1_QUALI = [q("Russell", "George", 63, "Mercedes", 1), q("Antonelli", "Kimi", 12, "Mercedes", 2)]

# Mirrors the real page: <h2>"Name - N points"</h2> followed by <p> entries (not <li>), then a "Zero points" heading.
RN365 = """<h1>2026 F1 driver penalty points total</h1><p>Intro text. Points expire after 12 months.</p>
<div class="content-field__redactor"><h2 class="">Franco Colapinto - four points</h2>
<p>One point - expires June 14th, 2027. For failing to slow for yellow flags during 2026 Barcelona-Catalunya Grand Prix.&nbsp;</p>
<p>Two points - expires August 23rd, 2027. For overtaking under yellow flags during 2026 Dutch Grand Prix.</p>
<p>One point - expires August 23rd, 2027. For not slowing under yellow flags during 2026 Dutch Grand Prix.</p></div>
<div class="content-field__redactor"><h2 class="">Carlos Sainz - two points</h2>
<p>Two points - expires October 26th, 2026. For a collision during the 2025 United States GP.</p></div>
<h2>Zero points</h2><p>Norris</p><p>Footer text - not a penalty.</p>"""
STATE = {"cal": CAL, "rn": RN365, "fail_results_until": {}, "fail_quali_until": {}, "fail_sprint_until": {}}


class Resp:
    def __init__(self, js=None, text=""): self._j, self.text, self.status_code = js, text, 200
    def json(self): return self._j
    def raise_for_status(self): pass


def fake_get(self, url, params=None, timeout=None):
    if "racingnews365" in url:
        if STATE["rn"] is None: raise requests.ConnectionError("blocked")
        return Resp(text=STATE["rn"])
    if "openf1.org/v1/sessions" in url: return Resp([{"session_key": 99, "date_start": "2026-03-13T07:30:00+00:00"}])
    if "openf1.org/v1/session_result" in url: return Resp([{"driver_number": 63, "position": 1}])
    if "openf1.org/v1/drivers" in url: return Resp([{"last_name": "Russell"}])
    if url.endswith("/2026.json"): return Resp(STATE["cal"])
    if url.endswith("driverstandings.json"): return Resp({"MRData": {"StandingsTable": {"StandingsLists": [{"DriverStandings": [{"Driver": {"familyName": "Antonelli"}}]}]}}})
    for kind, suffix in (("results", "/1/results.json"), ("quali", "/1/qualifying.json")):
        if url.endswith(suffix) and STATE[f"fail_{kind}_until"].get(1, 0) > 0:
            STATE[f"fail_{kind}_until"][1] -= 1
            r = Resp(); r.status_code = 429
            return r
    for kind, suffix in (("results", "/2/results.json"), ("quali", "/2/qualifying.json"), ("sprint", "/2/sprint.json")):
        if url.endswith(suffix) and STATE[f"fail_{kind}_until"].get(2, 0) > 0:
            STATE[f"fail_{kind}_until"][2] -= 1
            r = Resp(); r.status_code = 429
            return r
    tbl = {"/1/results.json": ("Results", R1_RACE), "/1/qualifying.json": ("QualifyingResults", R1_QUALI),
           "/2/results.json": ("Results", R2_RACE), "/2/qualifying.json": ("QualifyingResults", R2_QUALI),
           "/2/sprint.json": ("SprintResults", R2_SPRINT)}
    for suffix, (k, v) in tbl.items():
        if url.endswith(suffix): return Resp(wrap(k, v))
    raise AssertionError(url)


def _run(monkeypatch, rn=RN365):
    import time
    STATE["rn"] = rn
    monkeypatch.setattr(requests.Session, "get", fake_get)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    out = ROOT / "docs" / "data.json"
    if out.exists(): out.unlink()
    try:
        runpy.run_path(str(ROOT / "scripts" / "build_data.py"), run_name="__main__")
        return json.load(open(out))
    finally:
        STATE["rn"] = RN365
        STATE["fail_results_until"] = {}
        STATE["fail_quali_until"] = {}
        STATE["fail_sprint_until"] = {}
        if out.exists(): out.unlink()


def test_penalties_come_from_racingnews365_paragraphs(monkeypatch):
    d = _run(monkeypatch)
    assert d["penalty_source"] == "RacingNews365"
    col = [p for p in d["penalties"] if p["driver"] == "colapinto"]
    assert sorted((p["date"], p["points"]) for p in col) == [("2026-06-14", 1), ("2026-08-23", 1), ("2026-08-23", 2)]
    assert col[0]["event"][0].isupper() and not col[0]["event"].startswith("For ")
    assert not any(p["driver"] == "sainz" for p in d["penalties"])  # 2025-issued points (expire 2026) ignored
    assert d["penalties"] and all(p["date"].startswith("2026") for p in d["penalties"])
    assert not any("enalty" in w for w in d["warnings"])  # no penalty notes/flags


def test_page_unreadable_does_not_break_the_build(monkeypatch):
    d = _run(monkeypatch, None)
    assert d["penalties"] == [] and d["ftos"]


def test_pipeline(monkeypatch, tmp_path):
    monkeypatch.setattr(requests.Session, "get", fake_get)
    import time; monkeypatch.setattr(time, "sleep", lambda s: None)
    out = ROOT / "docs" / "data.json"
    if out.exists(): out.unlink()
    runpy.run_path(str(ROOT / "scripts" / "build_data.py"), run_name="__main__")
    d = json.load(open(out))
    by = {x["key"]: x for x in d["drivers"]}
    assert by["antonelli"]["by_round"]["2"] == 39  # matches the sheet's China (S) figure
    assert by["russell"]["by_round"]["2"] == 40.5
    assert by["norris"]["by_round"]["2"] == 7.5  # retired GP, sprint P4
    assert by["russell"]["by_round"]["1"] == 33
    f = {x["name"]: x for x in d["ftos"]}
    assert f["Brian"]["penalty_points"] == 4 and f["Brian"]["penalty_deduction"] == -20  # Colapinto: 2026 only
    assert all(p["date"].startswith("2026") for p in d["penalties"])
    assert d["races"][1]["sprint_pole"] == "russell"
    assert by["antonelli"]["detail"]["2"]["pole"] == 3 and by["antonelli"]["tier"] == 1
    assert by["russell"]["detail"]["2"]["sprint_pole"] == 1.5
    assert d["tiers"]["3"][0] == "Fernando Alonso" and d["rules"]["race_points"][0] == 30
    out.unlink()


def test_a_429_that_clears_on_retry_still_recovers_full_round_data(monkeypatch):
    """Regression test for the Mexico City GP bug: Jolpica rate-limiting (429) on every try within
    get_json used to silently return None, which build_data.py then indexed into, producing a
    confusing 'NoneType' object is not subscriptable warning and leaving the round incomplete.
    Simulate round 2's qualifying.json returning 429 for the first 2 calls (one get_json() burns
    through all 4 of its own tries on 429, i.e. it fully fails once), then succeeding on the
    build's own one-round retry - the round should come back fully scored, with no leftover warning."""
    STATE["fail_quali_until"] = {2: 4}  # exhausts get_json's internal 4 tries -> it raises -> round-level retry kicks in
    d = _run(monkeypatch)
    by = {x["key"]: x for x in d["drivers"]}
    assert by["antonelli"]["by_round"]["2"] == 39
    assert d["races"][1]["pole"] == "antonelli"
    assert not any("Round 2" in w for w in d["warnings"])


def test_recovers_even_if_the_first_retry_also_gets_rate_limited(monkeypatch):
    """8 fails = get_json's own 4 tries, twice over - exhausts the FIRST round-level retry too,
    so only the SECOND round-level retry (third attempt overall) should succeed."""
    STATE["fail_quali_until"] = {2: 8}
    d = _run(monkeypatch)
    by = {x["key"]: x for x in d["drivers"]}
    assert by["antonelli"]["by_round"]["2"] == 39
    assert not any("Round 2" in w for w in d["warnings"])


def test_a_429_that_never_clears_is_reported_clearly_not_as_nonetype(monkeypatch):
    """When even the round-level retry still hits 429 on every attempt, the round should be left
    incomplete (as before) but the warning text must name the real cause, not a NoneType error."""
    STATE["fail_results_until"] = {1: 99}  # never clears
    STATE["fail_quali_until"] = {1: 99}    # round 1 has no sprint, so with both of these failing,
                                           # every source for the round is empty and it stays "upcoming"
    d = _run(monkeypatch)
    assert d["races"][0]["status"] == "upcoming"
    assert any("Round 1" in w and "429" in w and "NoneType" not in w for w in d["warnings"])
