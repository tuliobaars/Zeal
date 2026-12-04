# SPDX-License-Identifier: MIT
# Zeal: CIG01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADLB = z.datasets("ADLB")

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'PARAMCD == "ALT"', 'AVISIT == "BASELINE"')

result = z.ggplot(adlb, z.aes(x="ACTARM", y="AVAL", colour="ACTARM"))
result = result + z.stat_summary(fun_data=z.fn("stat_mean_ci"), geom="errorbar", width=0.15, linewidth=0.8)
result = result + z.stat_summary(fun=z.fn("mean"), geom="point", size=3.0)
result = result + z.labs(title="Mean and 95% confidence interval of ALT at baseline", x="Treatment", y=z.paste0("ALT (", z.R("adlb$AVALU[1]"), ")"))
result = result + z.theme_minimal(base_size=13.0)
result = result + z.theme(z.arg("legend.position", "none"))

print(z.text(result))
