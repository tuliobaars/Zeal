# SPDX-License-Identifier: MIT
# Zeal: LTG01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADLB = z.datasets("ADLB")

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'PARAMCD %in% c("ALT", "CRP")', 'AVISIT != "SCREENING"')
adlb = z.group_by(adlb, "ACTARM", "PARAMCD", "AVISITN")
adlb = z.summarise(adlb, MEAN="mean(AVAL, na.rm = TRUE)", groups="drop")

result = z.xyplot(z.R("MEAN ~ AVISITN | PARAMCD"), groups="ACTARM", data=adlb, type="b", scales={"y": {"relation": "free"}}, auto_key={"columns": 3.0, "lines": True, "points": True}, xlab="Analysis Visit Number", ylab="Mean value", main="Mean laboratory values over time")

print(z.text(result))
