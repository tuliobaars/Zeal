# SPDX-License-Identifier: MIT
# Zeal: FDA Figure 1
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

df = z.mutate(z.arrange(z.distinct(z.select(z.filter(z.mutate(z.filter(ADSL, 'SAFFL == "Y"'), TRTDUR='as.numeric(lubridate::interval(TRTSDTM, TRTEDTM), "days")'), "!is.na(TRTDUR)"), "USUBJID", "ARM", "TRTDUR")), "desc(TRTDUR)"), PT_PCT="seq_len(n())/n() * 100")

result = z.ggplot(df, z.aes(x="TRTDUR", y="PT_PCT", group="ARM", color="ARM"))
result = result + z.geom_line()
result = result + z.labs(title="Time to Permanent Discontinuation of Study Drug, Safety Population", x="Time from first dose (days)", y="Percent of Patients (%)")
result = result + z.theme_bw()
result = result + z.theme(z.arg("legend.position", "bottom"), z.arg("legend.title", z.element_blank()))

print(z.text(result))
