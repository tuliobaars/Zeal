# SPDX-License-Identifier: MIT
# Zeal: KMG01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADTTE = z.datasets("ADTTE")

anl = z.filter(ADTTE, 'ITTFL == "Y"', 'PARAMCD == "OS"')
anl = z.mutate(anl, AVAL="day2month(AVAL)", is_event="CNSR == 0")
anl = z.df_explicit_na(anl)

result = z.g_km(df=anl, variables={"tte": "AVAL", "is_event": "is_event", "arm": "ARM"}, xlab="Time (Months)", annot_coxph=True)

print(z.text(result))
