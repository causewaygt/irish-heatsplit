"""Offline tests. Fixtures use field names seen in live SEMO files, 31 Dec 2026;
EirGrid and NIE shapes are assumed. Run: python3 tests/test_ni_map_probe.py"""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import requests
import ni_map_probe as p

DAY = "2026-12-30"


class R:
    def __init__(self, j=None, content=b""):
        self._j, self.content = j, content

    def json(self):
        return self._j


def doc(tag, rows):
    body = "".join("<%s %s/>" % (tag, " ".join(f'{k}="{v}"' for k, v in r.items()))
                   for r in rows)
    return f"<OutboundData Date='{DAY}'>{body}</OutboundData>".encode()


def halfhours(unit, field, value, **extra):
    return [{"TradeDate": DAY, "ResourceName": unit, field: value,
             "StartTime": f"{DAY}T{h:02d}:{m:02d}:00", **extra}
            for h in range(24) for m in (0, 30)]


def world(url, params=None):
    params = params or {}
    if url == p.SEMO:
        rid = params["DPuG_ID"]
        return R({"pagination": {"totalItems": 1}, "items": [
            {"DPuG_ID": rid, "Date": DAY, "ResourceName": rid,
             "PublishTime": "2026-12-31T15:00:01"}]})
    if url.startswith(p.SEMO_DOC):
        rid = url.rsplit("/", 1)[1]
        f = {"BM-086": ("MeteredMW", 6), "BM-096": ("DispatchQuantity", 6),
             "BM-101": ("AvgOutturnAvail", 10)}
        if rid in f:
            k, v = f[rid]
            x = {"ResourceType": "GEN", "Jurisdiction": "NI"}
            return R(content=doc("X", halfhours("GU_501670", k, v, **x)
                                 + halfhours("GU_509999", k, v, **x)
                                 + halfhours("I_NIMOYLE", k, 50)))
        return R(content=doc("X", [{"ResourceName": "GU_503350",
                                    "InstructionCode": "MWOF"}]))
    if url == p.EIRGRID:
        v = {"demand": 900, "generation": 700, "interconnection": 50}.get(
            params["chartType"], 10)
        name = "INTER_MOYLE" if v == 50 else "SYS"
        return R({"Rows": [{"EffectiveTime": "30-Dec-2026 01:00:00",
                            "FieldName": name, "Value": v},
                           {"EffectiveTime": "29-Dec-2026 01:00:00",
                            "FieldName": name, "Value": 99999}]})
    if url == p.NIE:
        return R({"total_count": 1, "results": [{
            "dataset_id": "nie-networks-assets-sites-grid-bulk-and-primary-sites",
            "fields": [{"name": "geo", "type": "geo_point_2d"}], "metas": {}}]})
    return R([{"site": "BROCKAGHBOY 110/33kV", "geo": {"lat": 55, "lon": -6.7}},
              {"site": "Omagh Main", "geo": None}])


def run(fake, argv=()):
    out = io.StringIO()
    with mock.patch.object(p, "http_get", fake), \
            mock.patch.object(p.time, "sleep"), contextlib.redirect_stdout(out):
        code = p.main(list(argv))
    return code, {q: (s, t) for q, s, t in p.VERDICTS}, out.getvalue()


class T(unittest.TestCase):
    def test_register(self):
        lines = p.REGISTER_TXT.strip().splitlines()
        self.assertEqual(len(p.REGISTER), len(lines))   # no duplicate GU ids
        self.assertTrue(all(g.startswith("GU_5") for g in p.REGISTER))

    def test_null_is_not_zero(self):
        s = p.unit_series([{"ResourceName": "a", "StartTime": DAY + "T00:00:00"}],
                          "MeteredMW")
        self.assertEqual(s, {})

    def test_spilled_half_hours_only_where_both_exist(self):
        self.assertEqual(p.spilled({"a": 10, "b": 10, "c": 9}, {"a": 6, "b": 12}),
                         (2.0, 1.0, 2))

    def test_latest_publication_wins(self):
        a = {"Date": DAY, "PublishTime": "2026-12-31T15:00:01"}
        b = {"Date": DAY, "PublishTime": "2026-12-31T13:54:36"}
        self.assertIs(p.latest_by_date([a, b])[DAY], a)

    def test_full_run(self):
        code, v, out = run(world)
        self.assertEqual(code, 0)
        self.assertEqual(v["Q1 LISTING"][0], "YES")
        self.assertEqual(v["Q2 METERED"][0], "PARTIAL")
        self.assertIn("GU_509999", out)
        self.assertEqual(v["Q3 COVERAGE"][0], "YES")
        self.assertIn("96 MWh below 240", v["Q4 DISPATCH"][1])
        self.assertIn("+150 MW", v["Q5 NORTH-SOUTH"][1])  # other day filtered
        self.assertIn("signs agree", out)
        self.assertIn("1 NI units", v["Q6 LIVE"][1])
        self.assertIn("1/", v["Q7 PLACES"][1])  # Omagh has no coordinates

    def test_everything_down_is_not_a_no(self):
        def dead(url, params=None):
            raise requests.ConnectionError("down")
        code, v, _ = run(dead)
        self.assertEqual(code, 0)
        self.assertEqual({s for s, _ in v.values()}, {"NOT ANSWERED"})
        self.assertEqual(len(v), 7)

    def test_ignored_filter_is_caught(self):
        def f(url, params=None):
            if url == p.SEMO:
                return R({"items": [{"DPuG_ID": "IDC", "Date": DAY}]})
            return world(url, params)
        _, v, _ = run(f)
        self.assertEqual(v["Q1 LISTING"][0], "NOT ANSWERED")

    def test_unexpected_shape_does_not_lose_other_probes(self):
        def f(url, params=None):
            return R(["odd"]) if url == p.NIE else world(url, params)
        code, v, _ = run(f)
        self.assertEqual((code, v["Q7 PLACES"][0]), (0, "NOT ANSWERED"))
        self.assertEqual(v["Q3 COVERAGE"][0], "YES")


if __name__ == "__main__":
    unittest.main()
