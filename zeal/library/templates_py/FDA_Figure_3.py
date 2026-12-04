# SPDX-License-Identifier: MIT
# Zeal: FDA Figure 3
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

df = z.ungroup(z.mutate(z.group_by(z.arrange(z.filter(z.mutate(z.filter(ADSL, 'SAFFL == "Y"'), TRTDUR='as.numeric(lubridate::interval(TRTSDTM, TRTEDTM), "days")', EVENT='as.numeric(!is.na(DCSREAS) & DCSREAS == "ADVERSE EVENT")'), "!is.na(TRTDUR)"), "ARM", "TRTDUR"), "ARM"), CUM_INC="cumsum(EVENT)/n() * 100"))

result = z.ggplot(df, z.aes(x="TRTDUR", y="CUM_INC", color="ARM"))
result = result + z.geom_step()
result = result + z.labs(title="Time to Adverse Event Leading to Treatment Discontinuation, Safety Population", x="Time from first dose (days)", y="Cumulative Incidence (%)")
result = result + z.theme_bw()
result = result + z.theme(z.arg("legend.position", "bottom"), z.arg("legend.title", z.element_blank()))

print(z.text(result))
