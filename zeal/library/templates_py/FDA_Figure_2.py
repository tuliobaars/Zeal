# SPDX-License-Identifier: MIT
# Zeal: FDA Figure 2
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

df = z.mutate(z.arrange(z.distinct(z.select(z.filter(ADSL, 'SAFFL == "Y"', "!is.na(EOSDY)"), "USUBJID", "ARM", "EOSDY")), "desc(EOSDY)"), PT_PCT="seq_len(n())/n() * 100")

result = z.ggplot(df, z.aes(x="EOSDY", y="PT_PCT", group="ARM", color="ARM"))
result = result + z.geom_line()
result = result + z.labs(title="Time to Last Follow Up, Safety Population", x="Time from first dose (days)", y="Percent of Patients (%)")
result = result + z.theme_bw()
result = result + z.theme(z.arg("legend.position", "bottom"), z.arg("legend.title", z.element_blank()))

print(z.text(result))
