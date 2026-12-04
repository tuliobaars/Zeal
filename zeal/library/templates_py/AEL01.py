# SPDX-License-Identifier: MIT
# Zeal: AEL01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADAE = z.datasets("ADAE")

adae = z.filter(ADAE, 'SAFFL == "Y"')
adae = z.df_explicit_na(adae)

out = z.select(adae, "AEBODSYS", "AEDECOD", "AELLT", "AETERM")
out = z.distinct(out)
out = z.arrange(out, "AEBODSYS", "AEDECOD", "AELLT", "AETERM")
out = z.var_relabel(out, AEBODSYS="MedDRA System Organ Class", AEDECOD="MedDRA Preferred Term", AELLT="MedDRA Lowest Level Term", AETERM="Investigator-Specified Adverse Event Term")

result = z.as_listing(out, key_cols=["AEBODSYS", "AEDECOD", "AELLT"], disp_cols=z.names(out))

print(z.text(result))
