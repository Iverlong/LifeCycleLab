"""Artificial fixtures only. Run from the tool root using unittest."""
import datetime as dt
from pathlib import Path
import tempfile
import unittest
import yaml
from compatibility import normalize as fmt


def doc(obj):
    return yaml.safe_dump(obj, allow_unicode=True, sort_keys=False).encode()


def fixture(rows="id,name\nr1,样本\n", index=None, case=None, seals="nested", **fields):
    base = dict(enterprise_id="demo", context_revision=3, blind_mode=False,
                cutoff_date=dt.date(2008, 1, 2), unknown_field=[1, 1.25, None, False, "保留"])
    base.update(fields)
    data = {fmt.CATALOG: rows.encode("utf-8-sig"),
            fmt.INDEX: doc(index if index is not None else dict(items=[dict(rights=dict(compute=False))]))}
    pairs = {k: "sha256:" + fmt.sha(v) for k, v in data.items()}
    if seals == "nested":
        for k, digest in pairs.items():
            base[fmt.DIGEST_SLOTS[k][0]] = dict(path=k, sha256=digest)
    elif seals:
        base[seals] = pairs
    if case:
        case(base)
    base["context_hash"] = fmt.context_hash(base)
    data[fmt.CONTEXT] = doc(base)
    return data


class Translate(unittest.TestCase):
    def test_period_round_trip(self):
        for value in ("1997年度，辅以1998年中报", "FY 1997", "1997", "基准期：1997财年",
                      dict(start="1997-01-01", end="1997-12-31")):
            before = fixture(reference_period=value)
            out, r = fmt.convert(before)
            self.assertEqual(out[fmt.CATALOG], before[fmt.CATALOG])
            self.assertEqual(out[fmt.INDEX], before[fmt.INDEX])
            after = fmt.decode(out[fmt.CONTEXT])
            self.assertEqual(after["reference_year"], "1997")
            self.assertEqual(after["reference_period"], value)
            self.assertEqual(after["unknown_field"], fmt.decode(before[fmt.CONTEXT])["unknown_field"])
            self.assertEqual(set(r["changes"]), {"reference_year", "frozen_files", "context_hash"})
            self.assertEqual(fmt.convert(out), (out, dict(fmt.convert(out)[1], changes={})))

    def test_unsupported_interval_or_date(self):
        for kw in (dict(acquired_date="2018-01-01"), dict(reference_period="2000至2001"),
                   dict(reference_period="2001年度，2002年度"),
                   dict(as_of="2004-02-30"), dict(snapshot_date="2001"),
                   dict(reference_period="2007年半年", as_of="2011-01-12"),
                   dict(as_of="2018-01-30", snapshot_date="2018-02-01")):
            with self.assertRaises(ValueError):
                fmt.convert(fixture(**kw))

    def test_snapshot(self):
        for when in (dt.date(2008, 2, 29), "2008-02-29"):
            out, r = fmt.convert(fixture(as_of=when, seals="frozen_inputs"))
            self.assertTrue(r["period"]["year_is_snapshot_only"])
            self.assertEqual(r["period"]["inferred_row_years"], 0)
            self.assertEqual(fmt.decode(out[fmt.CONTEXT])["reference_year"], "2008")
            self.assertEqual(fmt.decode(out[fmt.CONTEXT])["as_of"], when)
        with self.assertRaises(ValueError):
            fmt.convert(fixture("id,year_basis\nid1,confirmed\n", as_of="2008-12-01"))

    def test_unanimity(self):
        data = fixture("id,reference_year\nr1,2010\nr2,2010\n")
        self.assertEqual(fmt.convert(data)[1]["period"]["basis"], "catalog_unanimous")
        for kw in (dict(reporting_year=2001, base_year=2002),
                   dict(reference_year=2003, reference_period="2004年"),
                   dict(reference_year="2008", index=dict(reference_year=2009)),
                   dict(reference_year="", rows="id,reference_year\nr2,2010\nr3,\n"),
                   dict(rows="id,reference_year\nr2,2010\nr3,2011\n"),
                   dict(reference_year=1988, index=dict(enterprise_id="other"))):
            with self.assertRaises(ValueError):
                fmt.convert(fixture(**kw))

    def test_policy(self):
        msg = "执行前复核相关限制。"
        out, r = fmt.convert(fixture(reference_year=2010, blind_policy=msg))
        ctx = fmt.decode(out[fmt.CONTEXT])
        self.assertEqual(ctx["blind_policy"], {"text": msg})
        self.assertEqual(ctx["cutoff_date"], dt.date(2008, 1, 2))
        self.assertIs(ctx["blind_mode"], False)
        self.assertEqual(ctx["reference_year"], 2010)
        for pol in (1, [], "禁用证据", "Not after 2003", "截至二〇一一年", "holdout", "排除某项"):
            with self.assertRaises(ValueError):
                fmt.convert(fixture(reference_year=2010, blind_policy=pol))
        for kw in (dict(blind_mode=True), dict(index=dict(blind_policy="do not touch")),
                   dict(rows="id,blind_mode\na,true\n")):
            with self.assertRaises(ValueError):
                fmt.convert(fixture(reference_year=2009, blind_policy=msg, **kw))

    def test_existing_mapping_and_no_digest_fabrication(self):
        for seals in ("frozen_files", None):
            data = fixture(reference_year=2007, seals=seals, blind_policy={"cutoff_date": "2005-01-01"})
            out, r = fmt.convert(data)
            self.assertEqual(out, data)
            self.assertEqual(r["changes"], {})

    def test_tamper(self):
        for k in fmt.FILES:
            data = fixture(reference_year=2011)
            data[k] += (b"\nextra: value\n" if k == fmt.CONTEXT else b"\n")
            with self.assertRaises(ValueError):
                fmt.convert(data)
        for key in ("frozen_inputs", "frozen_files"):
            with self.assertRaises(ValueError):
                fmt.convert(fixture(reference_year=2008, case=lambda root: root.update(
                    {key: {fmt.CATALOG: "0"*64}})))
        with self.assertRaises(ValueError):
            fmt.decode(b"p: abc\np: def\n")
        with self.assertRaises(ValueError):
            fmt.convert(fixture("id,id\n1,2\n", reference_year=2010))

    def test_exclusive_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "in"
            data = fixture(snapshot_date="2009-10-11")
            for k, v in data.items():
                p = src / k
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(v)
            out = root / "out"
            fmt.create_copy(src, out)
            self.assertEqual(fmt.unpack(src), data)
            self.assertEqual(fmt.unpack(out / "inputs"), fmt.convert(data)[0])
            for dest in (src, src / "nested", out):
                with self.assertRaises(ValueError):
                    fmt.create_copy(src, dest)


if __name__ == "__main__":
    unittest.main()
