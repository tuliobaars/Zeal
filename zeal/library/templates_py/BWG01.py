# SPDX-License-Identifier: MIT
# Zeal: BWG01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADLB = z.datasets("ADLB")

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'PARAMCD == "ALT"', 'AVISIT != "SCREENING"')
adlb = z.mutate(adlb, AVISIT="droplevels(factor(AVISIT))")

result = z.ggplot(adlb, z.aes(x="AVISIT", y="AVAL", fill="ACTARM"))
result = result + z.geom_boxplot(z.arg("outlier.size", 0.8), z.arg("width", 0.7), position=z.position_dodge(width=0.8))
result = result + z.stat_summary(fun=z.fn("mean"), geom="point", shape=23.0, size=2.0, fill="white", position=z.position_dodge(width=0.8))
result = result + z.labs(title="Alanine Aminotransferase by visit", x="Analysis Visit", y=z.paste0("ALT (", z.R("adlb$AVALU[1]"), ")"), fill="Treatment")
result = result + z.theme_minimal(base_size=13.0)
result = result + z.theme(z.arg("axis.text.x", z.element_text(angle=30.0, hjust=1.0)))

print(z.text(result))
