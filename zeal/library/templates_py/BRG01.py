# SPDX-License-Identifier: MIT
# Zeal: BRG01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')

# percentage of patients with at least one AE, by system organ class and arm
anl = z.distinct(adae, "USUBJID", "ACTARM", "AEBODSYS")
anl = z.count(anl, "ACTARM", "AEBODSYS", name="n")
anl = z.left_join(anl, z.count(adsl, "ACTARM", name="N"), by="ACTARM")
anl = z.mutate(anl, pct="100 * n/N")

result = z.ggplot(anl, z.aes(x="pct", y="reorder(AEBODSYS, pct)", fill="ACTARM"))
result = result + z.geom_col(position=z.position_dodge(width=0.8), width=0.75)
result = result + z.labs(title="Patients with at least one adverse event by system organ class", x="Patients (%)", y=None, fill="Treatment")
result = result + z.theme_minimal(base_size=13.0)

print(z.text(result))
